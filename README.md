# Smartbrick — Raspberry Pi DAQ System

A Raspberry Pi–based data acquisition system for continuous voltage and thermocouple measurement using MCC DAQ HATs, with real-time GUI display, CSV logging, and USB backup.

---

## Hardware

| Component | Role |
|-----------|------|
| Raspberry Pi | Host computer |
| MCC 128 HAT | 4-channel differential voltage measurement |
| MCC 134 HAT | 4-channel thermocouple measurement |
| USB drive | Optional backup logging target |

![Hardware setup](IMG_6419%202.png)
![Board close-up](IMG_6492.png)
![Deployed system](IMG_64202.png)

---

## Features

- **Real-time GUI** — Live voltage and temperature readouts with scrollable Tkinter interface and embedded Matplotlib plots.
- **Multi-board support** — Automatically detects available MCC 128 / MCC 134 HATs; works with one or both boards present.
- **Signal filtering** — 20-sample-per-loop voltage averaging with a sliding-window moving average; thermocouple smoothing with retry logic to reject transient `-7777` / `-9999` error codes.
- **Robust thermocouple reads** — Configurable retry attempts, plausibility range checking (−200 °C to 1350 °C), and periodic diagnostic logging of error rates per channel.
- **CSV logging** — Automatic daily file rotation (`daq_log_YYYYMMDD.csv`), with optional simultaneous USB drive backup.
- **Data analysis notebook** — Jupyter notebook (`dataplotting.ipynb`) to stitch daily CSVs, filter invalid readings, and chart data over time.

---


---

## Live Recording



---

## Quick Start

```bash
# On the Raspberry Pi with MCC DAQ HATs installed:
python3 daq_usb.py
```

1. Select thermocouple types when prompted (J / K / T / E / R / S / B / N).
2. Set the sample interval and click **Start**.
3. Click **Start Logging** to write CSV files.
4. Optionally enable **USB Logging** to mirror data to a removable drive.

---

## Data Analysis

```bash
pip install pandas matplotlib numpy
jupyter notebook dataplotting.ipynb
```

The notebook:
1. Concatenates all `daq_log_*.csv` files chronologically into `daq_log_all.csv`.
2. Replaces error values (`-7777`, `-9999`) with gaps.
3. Plots thermocouple and voltage data over selectable date ranges.

---

## File Overview

| File | Description |
|------|-------------|
| `daq_usb.py` | Main DAQ logger — GUI, acquisition, filtering, CSV + USB logging |
| `dataplotting.ipynb` | Jupyter notebook for post-processing and visualization |
| `XDM1041usb.py` | Refactored XDM1041 multimeter logger with USB support and daily file rotation |
| `daq_log_*.csv` | Daily measurement logs |

---

## Skills Demonstrated

- **Embedded Python** — Real-time hardware interfacing on Raspberry Pi via `daqhats` library
- **Signal processing** — Moving average filters, retry-based outlier rejection, plausibility windowing
- **GUI development** — Multi-panel Tkinter application with embedded Matplotlib charting
- **Data engineering** — Automated daily log rotation, USB backup, CSV stitching
- **Data analysis & visualization** — Pandas/Matplotlib pipeline for time-series exploration
- **Instrument control** — Serial SCPI communication with XDM1041 multimeter
