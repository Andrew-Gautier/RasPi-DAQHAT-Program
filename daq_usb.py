#!/usr/bin/env python
# -*- coding: utf-8 -*-
# 6-24-25 Updating this daq client to add optional USB writing for a backup storage of files. 
# 10-22-25 Update: Adding moving average filter to voltage measurement and changing output file to reset every day. 
# Updated 11-14-25 Attempting to fix issue where USB logging fails when only one board is present + address bad TC collection. 
import os
import glob
import shutil
import sys
import time
import csv
from datetime import datetime
from daqhats import hat_list, HatIDs, mcc128, mcc134, OptionFlags, AnalogInputMode, AnalogInputRange, TcTypes
import tkinter as tk
from tkinter import ttk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import threading

class DAQDataLogger:
    def __init__(self, root):
        self.root = root
        self.root.title("Multi-DAQ Data Logger")
        
        # Initialize DAQ variables
        self.mcc128 = None
        self.mcc134 = None
        self.running = False
        self.logging = False
        self.sample_interval = 1.0  # seconds
        self.usb_drives = []
        self.usb_logging = False
        self.usb_log_path = None
        self.current_log_date = None

        # Initialize DAQ HATs first to know which boards are present
        self.initialize_daq()
        
        # Measurement configuration
        self.voltage_channels = 4 if self.mcc128 else 0
        self.tc_channels = 4 if self.mcc134 else 0
        self.tc_types = {}  # Channel: TcType mapping for MCC 134
        
        # Configure thermocouple types if MCC134 is present
        if self.mcc134:
            self.configure_thermocouple_types()
        
        # Moving average filter settings
        self.filter_window_size = 10  # Number of samples to average
        self.voltage_filter_buffers = {i: [] for i in range(self.voltage_channels)}
        # Thermocouple smoothing & diagnostics
        self.tc_filter_window_size = 5  # small window for quick response
        self.tc_filter_buffers = {i: [] for i in range(self.tc_channels)}
        self.tc_error_counts = {i: 0 for i in range(self.tc_channels)}
        self.loop_counter = 0

        # Data storage
        self.voltage_data = {i: [] for i in range(self.voltage_channels)}
        self.tc_data = {i: [] for i in range(self.tc_channels)}
        self.timestamps = []

        # Setup GUI
        self.setup_gui()

    def apply_moving_average(self, channel, new_value):
        """Apply moving average filter to a single channel"""
        buffer = self.voltage_filter_buffers[channel]
        buffer.append(new_value)
        
        # Keep only the last N samples
        if len(buffer) > self.filter_window_size:
            buffer.pop(0)
        
        # Return average of buffer
        return sum(buffer) / len(buffer)

    def apply_tc_smoothing(self, channel, value):
        """Apply moving average smoothing to thermocouple channel (valid values only)."""
        # Pass through sentinel/invalid values so caller can count and display gap.
        if value in (-7777, -9999) or value is None:
            return value
        # Basic physical plausibility range (adjust if using high-temp thermocouples)
        if not (-200.0 <= value <= 1350.0):
            return -7777
        buf = self.tc_filter_buffers[channel]
        buf.append(value)
        if len(buf) > self.tc_filter_window_size:
            buf.pop(0)
        return sum(buf) / len(buf)

    def read_tc_channel(self, channel, attempts=3, delay=0.05):
        """Robust thermocouple read with retries.

        Returns first plausible value; if all attempts fail, returns last invalid sentinel.
        """
        last_val = -7777
        for _ in range(attempts):
            val = self.mcc134.t_in_read(channel)
            if val not in (-7777, -9999) and -200.0 <= val <= 1350.0:
                return val
            last_val = val
            time.sleep(delay)
        return last_val

    def detect_usb_drives(self):
        usb_devices = []
        # Typical USB mount points on Linux
        possible_mounts = ['/media/mae/*', '/mnt/*', '/run/media/*']
    
        for mount_pattern in possible_mounts:
            for mount_point in glob.glob(mount_pattern):
                if os.path.ismount(mount_point):
                    usb_devices.append(mount_point)

        # De-duplicate and sort for stable dropdown order
        usb_devices = sorted(set(usb_devices))
        return usb_devices

    def configure_thermocouple_types(self):
        """Terminal-based configuration for thermocouple types per channel"""
        tc_options = {
            'J': TcTypes.TYPE_J,
            'K': TcTypes.TYPE_K,
            'T': TcTypes.TYPE_T,
            'E': TcTypes.TYPE_E,
            'R': TcTypes.TYPE_R,
            'S': TcTypes.TYPE_S,
            'B': TcTypes.TYPE_B,
            'N': TcTypes.TYPE_N
        }
        
        print("\nConfigure thermocouple types for MCC 134 (enter letter):")
        for channel in range(4):
            while True:
                try:
                    choice = input(f"Channel {channel} type [J/K/T/E/R/S/B/N] (default K): ").upper()
                    if not choice:
                        choice = 'K'
                    tc_type = tc_options[choice]
                    self.mcc134.tc_type_write(channel, tc_type)
                    self.tc_types[channel] = tc_type
                    break
                except (KeyError, ValueError):
                    print("Invalid type. Valid options: J, K, T, E, R, S, B, N")

    def initialize_daq(self):
        """Initialize detected DAQ HAT boards"""
        # Initialize MCC 128 if present
        mcc128_list = hat_list(filter_by_id=HatIDs.MCC_128)
        if mcc128_list:
            self.mcc128 = mcc128(mcc128_list[0].address)
            self.mcc128.a_in_mode_write(AnalogInputMode.DIFF)
            self.mcc128.a_in_range_write(AnalogInputRange.BIP_10V)
            print("MCC 128 initialized in differential mode")
        
        # Initialize MCC 134 if present
        mcc134_list = hat_list(filter_by_id=HatIDs.MCC_134)
        if mcc134_list:
            self.mcc134 = mcc134(mcc134_list[0].address)
            print("MCC 134 detected - thermocouple configuration required")

        if not self.mcc128 and not self.mcc134:
            print("No DAQ boards found!")
            self.root.destroy()
            sys.exit(1)

    def setup_gui(self):
        """Set up the GUI components with scrollbars"""
        # Control frame (no scroll needed)
        control_frame = ttk.Frame(self.root, padding="10")
        control_frame.grid(row=0, column=0, columnspan=2, sticky="ew")
        
        # Add control buttons
        self.start_button = ttk.Button(control_frame, text="Start", command=self.start_acquisition)
        self.start_button.grid(row=0, column=0, padx=5)
        
        self.stop_button = ttk.Button(control_frame, text="Stop", command=self.stop_acquisition, state=tk.DISABLED)
        self.stop_button.grid(row=0, column=1, padx=5)
        
        self.log_button = ttk.Button(control_frame, text="Start Logging", command=self.toggle_logging)
        self.log_button.grid(row=0, column=2, padx=5)
        
        self.status_label = ttk.Label(control_frame, text="Status: Stopped")
        self.status_label.grid(row=0, column=3, padx=10)
        
        ttk.Label(control_frame, text="Sample Interval (s):").grid(row=0, column=4, padx=5)
        self.interval_entry = ttk.Entry(control_frame, width=5)
        self.interval_entry.insert(0, str(self.sample_interval))
        self.interval_entry.grid(row=0, column=5, padx=5)
        
        self.usb_drives = self.detect_usb_drives()
        usb_frame = ttk.Frame(control_frame)
        usb_frame.grid(row=1, column=0, columnspan=6, sticky="ew", pady=5)

        if self.usb_drives:
            ttk.Label(usb_frame, text="USB Drive:").grid(row=0, column=0, padx=5)
            self.usb_var = tk.StringVar()
            self.usb_dropdown = ttk.Combobox(usb_frame, textvariable=self.usb_var, 
                                            values=self.usb_drives, state='readonly')
            self.usb_dropdown.grid(row=0, column=1, padx=5)
            if self.usb_drives:
                self.usb_dropdown.current(0)
            
            self.usb_log_button = ttk.Button(usb_frame, text="Enable USB Logging", 
                                           command=self.toggle_usb_logging)
            self.usb_log_button.grid(row=0, column=2, padx=5)
            
            self.usb_status = ttk.Label(usb_frame, text="USB: Not logging")
            self.usb_status.grid(row=0, column=3, padx=5)
        else:
            ttk.Label(usb_frame, text="No USB drives detected").grid(row=0, column=0, padx=5)

        # Create a container frame for the data display
        container = ttk.Frame(self.root)
        container.grid(row=1, column=0, sticky="nsew")
        
        # Create a canvas for the measurement panel with scrollbar
        self.measure_canvas = tk.Canvas(container)
        self.measure_scrollbar = ttk.Scrollbar(container, orient="vertical", command=self.measure_canvas.yview)
        self.measure_frame = ttk.Frame(self.measure_canvas)
        
        self.measure_frame.bind(
            "<Configure>",
            lambda e: self.measure_canvas.configure(
                scrollregion=self.measure_canvas.bbox("all")
            )
        )
        
        self.measure_canvas.create_window((0, 0), window=self.measure_frame, anchor="nw")
        self.measure_canvas.configure(yscrollcommand=self.measure_scrollbar.set)
        
        # Create frames based on detected boards in the scrollable frame
        row_counter = 0
        if self.mcc128:
            voltage_frame = ttk.LabelFrame(self.measure_frame, text="MCC 128 Voltage Measurements", padding="10")
            voltage_frame.grid(row=row_counter, column=0, sticky="nsew", padx=5, pady=5)
            self.voltage_labels = []
            for i in range(self.voltage_channels):
                frame = ttk.Frame(voltage_frame)
                frame.grid(row=i, column=0, sticky="w", pady=2)
                ttk.Label(frame, text=f"Diff Pair {i}:").grid(row=0, column=0, padx=5)
                label = ttk.Label(frame, text="0.000 mV", width=12)
                label.grid(row=0, column=1, padx=5)
                self.voltage_labels.append(label)
            row_counter += 1
        
        if self.mcc134:
            tc_frame = ttk.LabelFrame(self.measure_frame, text="MCC 134 Temperature Measurements", padding="10")
            tc_frame.grid(row=row_counter, column=0, sticky="nsew", padx=5, pady=5)
            self.tc_labels = []
            for i in range(self.tc_channels):
                frame = ttk.Frame(tc_frame)
                frame.grid(row=i, column=0, sticky="w", pady=2)
                ttk.Label(frame, text=f"TC {i}:").grid(row=0, column=0, padx=5)
                label = ttk.Label(frame, text="0.00 °C", width=12)
                label.grid(row=0, column=1, padx=5)
                self.tc_labels.append(label)
            row_counter += 1
        
        # Pack the measurement canvas and scrollbar
        self.measure_canvas.grid(row=0, column=0, sticky="nsew")
        self.measure_scrollbar.grid(row=0, column=1, sticky="ns")
        
        # Create a container for the graph display with scrollbar
        graph_container = ttk.Frame(self.root)
        graph_container.grid(row=1, column=1, sticky="nsew")
        
        # Create a canvas for the graph panel with scrollbar
        self.graph_canvas = tk.Canvas(graph_container)
        self.graph_scrollbar = ttk.Scrollbar(graph_container, orient="vertical", command=self.graph_canvas.yview)
        self.graph_frame = ttk.Frame(self.graph_canvas)
        
        self.graph_frame.bind(
            "<Configure>",
            lambda e: self.graph_canvas.configure(
                scrollregion=self.graph_canvas.bbox("all")
            )
        )
        
        self.graph_canvas.create_window((0, 0), window=self.graph_frame, anchor="nw")
        self.graph_canvas.configure(yscrollcommand=self.graph_scrollbar.set)
        
        # Graph display in the scrollable frame
        graph_display_frame = ttk.LabelFrame(self.graph_frame, text="Data Plot", padding="10")
        graph_display_frame.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)
        
        self.figure = Figure(figsize=(10, 6), dpi=100)
        self.ax1 = self.figure.add_subplot(211) if self.mcc128 else None
        self.ax2 = self.figure.add_subplot(212) if self.mcc134 else None
        
        self.voltage_lines = []
        self.tc_lines = []
        
        if self.mcc128:
            self.ax1.set_ylabel('Voltage (mV)')
            self.voltage_lines = [self.ax1.plot([], [], label=f'Voltage {i}')[0]
                                for i in range(self.voltage_channels)]
            self.ax1.legend()
        
        if self.mcc134:
            self.ax2.set_xlabel('Time')
            self.ax2.set_ylabel('Temperature (°C)')
            self.tc_lines = [self.ax2.plot([], [], label=f'TC {i}')[0]
                           for i in range(self.tc_channels)]
            self.ax2.legend()
        
        self.figure.tight_layout()
        self.canvas = FigureCanvasTkAgg(self.figure, master=graph_display_frame)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # Pack the graph canvas and scrollbar
        self.graph_canvas.grid(row=0, column=0, sticky="nsew")
        self.graph_scrollbar.grid(row=0, column=1, sticky="ns")
        
        # Configure grid weights
        self.root.columnconfigure(0, weight=1)
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(1, weight=1)
        
        # Make the frames expand with window resizing
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)
        
        graph_container.grid_rowconfigure(0, weight=1)
        graph_container.grid_columnconfigure(0, weight=1)
    
    def acquisition_loop(self):
        """Main acquisition loop for detected boards"""
        readings_per_loop = 20  # Number of readings per channel per loop
        delay_between_readings = 0.005  # 5 ms delay between readings

        while self.running:
            start_time = time.time()
            timestamp = datetime.now()
            self.loop_counter += 1

            readings = {'voltages': [], 'temperatures': []}

            if self.mcc128:
                raw_voltages = []
                for i in range(self.voltage_channels):
                    samples = []
                    for _ in range(readings_per_loop):
                        samples.append(self.mcc128.a_in_read(i, OptionFlags.DEFAULT))
                        time.sleep(delay_between_readings)
                    avg_sample = sum(samples) / readings_per_loop
                    raw_voltages.append(avg_sample)

                # Apply moving average filter to each voltage channel
                filtered_voltages = []
                for i, raw_voltage in enumerate(raw_voltages):
                    filtered_voltage = self.apply_moving_average(i, raw_voltage)
                    filtered_voltages.append(filtered_voltage)

                readings['voltages'] = filtered_voltages

            if self.mcc134:
                tc_values = []
                for ch in range(self.tc_channels):
                    raw = self.read_tc_channel(ch)
                    smoothed = self.apply_tc_smoothing(ch, raw)
                    if smoothed in (-7777, -9999):
                        self.tc_error_counts[ch] += 1
                    tc_values.append(smoothed)
                readings['temperatures'] = tc_values

            # Periodic diagnostics to help identify persistent issues
            if self.mcc134 and self.loop_counter % 200 == 0:
                total = self.loop_counter
                for ch in range(self.tc_channels):
                    errs = self.tc_error_counts[ch]
                    pct = (errs / total * 100.0) if total else 0.0
                    print(f"[TC Diagnostics] Channel {ch}: {errs} invalid ({pct:.1f}%)")

            self.root.after(0, self.update_display, timestamp, readings)

            elapsed = time.time() - start_time
            time.sleep(max(0, self.sample_interval - elapsed))
            
    def update_display(self, timestamp, readings):
        """Update GUI with new data"""
        if self.mcc128:
            for i, value in enumerate(readings['voltages']):
                self.voltage_labels[i].config(text=f"{value*1000:.2f} mV")
                self.voltage_data[i].append(value*1000)
        
        if self.mcc134:
            for i, value in enumerate(readings['temperatures']):
                if value in (-7777, -9999):
                    # Show blank and store NaN for plotting gap
                    self.tc_labels[i].config(text="---")
                    self.tc_data[i].append(float('nan'))
                else:
                    self.tc_labels[i].config(text=f"{value:.2f} °C")
                    self.tc_data[i].append(value)
        
        self.timestamps.append(timestamp)
        max_samples = 100
        if len(self.timestamps) > max_samples:
            self.timestamps = self.timestamps[-max_samples:]
            for i in self.voltage_data:
                self.voltage_data[i] = self.voltage_data[i][-max_samples:]
            for i in self.tc_data:
                self.tc_data[i] = self.tc_data[i][-max_samples:]
        
        # Update plots
        if self.mcc128:
            self.ax1.clear()
            for i in range(self.voltage_channels):
                self.ax1.plot(self.timestamps, self.voltage_data[i], label=f'Voltage {i}')
            self.ax1.set_ylabel('Voltage (mV)')
            self.ax1.legend()
        
        if self.mcc134:
            self.ax2.clear()
            for i in range(self.tc_channels):
                self.ax2.plot(self.timestamps, self.tc_data[i], label=f'TC {i}')
            self.ax2.set_xlabel('Time')
            self.ax2.set_ylabel('Temperature (°C)')
            self.ax2.legend()
        
        self.figure.autofmt_xdate()
        self.canvas.draw()
        
        if self.logging:
            self.log_data(timestamp, readings)

    def check_daily_rotation(self, timestamp):
        """Check if we need to rotate log file based on date change"""
        current_date = timestamp.date()
        
        if self.current_log_date != current_date:
            self.current_log_date = current_date
            self.create_log_file()

    def create_log_file(self):
        """Create new log file with headers for present boards"""
        # Generate filename with current date
        self.log_filename = f"daq_log_{self.current_log_date.strftime('%Y%m%d')}.csv"
        
        headers = ['Timestamp']
        if self.mcc128:
            headers += [f'Voltage_{i}' for i in range(self.voltage_channels)]
        if self.mcc134:
            headers += [f'TC_{i}' for i in range(self.tc_channels)]
        
        # Create main log file
        with open(self.log_filename, 'w', newline='') as f:
            csv.writer(f).writerow(headers)
        
        # Create USB log file if enabled
        if self.usb_logging:
            usb_filename = os.path.join(self.usb_log_path, self.log_filename)
            with open(usb_filename, 'w', newline='') as f:
                csv.writer(f).writerow(headers)

    def write_data_row(self, filename, timestamp, readings):
        """Write a single data row to specified file"""
        try:
            with open(filename, 'a', newline='') as f:
                writer = csv.writer(f)
                row = [timestamp.isoformat()]
                if self.mcc128:
                    row += readings['voltages']
                if self.mcc134:
                    row += readings['temperatures']
                writer.writerow(row)
            return True
        except Exception as e:
            print(f"Error writing to {filename}: {e}")
            return False

    def log_data(self, timestamp, readings):
        """Write data to log file with daily rotation"""
        # Check if we need to rotate files based on date
        self.check_daily_rotation(timestamp)
        
        # Write to main log file
        if not self.write_data_row(self.log_filename, timestamp, readings):
            # Attempt to recover by creating a new log file
            try:
                self.create_log_file()
                self.write_data_row(self.log_filename, timestamp, readings)
            except Exception as e:
                print(f"Could not recover from log error: {e}")
                self.logging = False
                self.log_button.config(text="Start Logging")
                return
        
        # Write to USB log file if enabled
        if self.usb_logging:
            usb_filename = os.path.join(self.usb_log_path, self.log_filename)
            if not self.write_data_row(usb_filename, timestamp, readings):
                print("Error writing to USB - disabling USB logging")
                self.usb_logging = False
                self.usb_log_button.config(text="Enable USB Logging")
                self.usb_status.config(text="USB: Error - logging disabled")

    def toggle_usb_logging(self):
        # Prevent toggle if no drives detected or dropdown not initialized
        if not self.usb_drives or not hasattr(self, 'usb_var'):
            print("USB logging toggle requested but no USB drives detected.")
            return

        self.usb_logging = not self.usb_logging

        if self.usb_logging:
            selected_drive = self.usb_var.get()
            if not selected_drive:
                print("No USB drive selected.")
                self.usb_logging = False
                return
            self.usb_log_path = os.path.join(selected_drive, "daq_logs")
            try:
                os.makedirs(self.usb_log_path, exist_ok=True)
            except OSError as e:
                print(f"Failed to create USB log directory: {e}")
                self.usb_logging = False
                return
            self.usb_log_button.config(text="Disable USB Logging")
            self.usb_status.config(text=f"USB: Logging to {self.usb_log_path}")
            # Create USB log file if we're already logging
            if self.logging and hasattr(self, 'log_filename'):
                usb_filename = os.path.join(self.usb_log_path, self.log_filename)
                headers = ['Timestamp']
                if self.mcc128:
                    headers += [f'Voltage_{i}' for i in range(self.voltage_channels)]
                if self.mcc134:
                    headers += [f'TC_{i}' for i in range(self.tc_channels)]
                try:
                    with open(usb_filename, 'w', newline='') as f:
                        csv.writer(f).writerow(headers)
                except OSError as e:
                    print(f"Failed to initialize USB log file: {e}")
                    self.usb_logging = False
                    self.usb_log_button.config(text="Enable USB Logging")
                    self.usb_status.config(text="USB: Not logging")
        else:
            self.usb_log_button.config(text="Enable USB Logging")
            self.usb_status.config(text="USB: Not logging")

    def start_acquisition(self):
        """Start data acquisition for detected boards"""
        try:
            self.sample_interval = float(self.interval_entry.get())
            if self.sample_interval <= 0:
                raise ValueError
        except ValueError:
            print("Invalid interval value")
            return
        
        self.running = True
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.status_label.config(text="Status: Running")
        
        self.acquisition_thread = threading.Thread(target=self.acquisition_loop, daemon=True)
        self.acquisition_thread.start()

    def stop_acquisition(self):
        """Stop data acquisition"""
        self.running = False
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.status_label.config(text="Status: Stopped")
        if hasattr(self, 'acquisition_thread'):
            self.acquisition_thread.join()

    def toggle_logging(self):
        """Toggle data logging to CSV"""
        self.logging = not self.logging
        if self.logging:
            self.log_button.config(text="Stop Logging")
            status_text = "Status: Running & Logging" if self.running else "Status: Logging"
            self.status_label.config(text=status_text)
            # Initialize current log date and create first log file
            self.current_log_date = datetime.now().date()
            self.create_log_file()
        else:
            self.log_button.config(text="Start Logging")
            status_text = "Status: Running" if self.running else "Status: Stopped"
            self.status_label.config(text=status_text)

def main():
    root = tk.Tk()
    app = DAQDataLogger(root)
    root.mainloop()

if __name__ == "__main__":
    main()