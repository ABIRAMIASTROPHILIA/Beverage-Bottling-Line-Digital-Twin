# Beverage Bottling Line Digital Twin: Stochastic Bottleneck & OEE Optimization

[**Live Application – Explore the 3D Beverage Bottling Factory**](https://abiramiastrophilia-beverage-bottling-digital-twin-final-lls3za.streamlit.app/)

![Shift Throughput Comparison](digital_twin_throughput_comparison.png)

## Overview

A stochastic **Discrete-Event Simulation (DES)** and **Monte Carlo Digital Twin** modeling a 4-stage high-speed beverage bottling line (**Filler → Capper → Labeler → Palletizer**) in Python (`SimPy`). Built to quantify cascading bottleneck propagation, conveyor accumulation buffer sizing, and Overall Equipment Effectiveness (**OEE**) under random machine micro-stoppages.

The project has also been extended into an interactive **3D Beverage Bottling Factory Digital Twin**, developed using Streamlit and Three.js, providing a visual representation of the manufacturing environment, production processes, machine breakdowns, technician dispatch, labour activities, packaging and finished-goods dispatch.

**Explore the deployed application:** [Beverage Bottling Line Digital Twin](https://abiramiastrophilia-beverage-bottling-digital-twin-final-lls3za.streamlit.app/)

## Interactive 3D Factory Simulation

The expanded application provides an interactive factory environment with the following features:

- **3D Factory Visualisation:** Factory layout with separate production, maintenance, quality inspection, packing and dispatch areas.
- **Bottle-Level Tracking:** Individual bottle identification and production history, including processing, queue, conveyor and lead times.
- **Production Line Simulation:** Bottle movement through the manufacturing stages.
- **Machine Breakdowns:** Stochastic equipment failures and simulated production interruptions.
- **Technician Dispatch:** Technician allocation, travel time, repair duration and machine recovery.
- **Labour Activities:** Simulated workers collecting finished bottles and moving them to packaging.
- **Quality Inspection:** Individual bottle rejection modelling.
- **Packaging and Dispatch:** Finished bottles grouped into cases and moved to the dispatch area.
- **Machine Performance Analytics:** Machine busy time, failures, repair delays and bottle queue time.
- **Interactive Playback:** Play, pause, reset, camera controls and adjustable simulation speed.
- **Timestamped Event History:** Production and maintenance events recorded using simulated factory time.

The factory simulation is an illustrative discrete-event model and is not connected to live industrial PLC or SCADA systems.

---

## Problem Statement

In high-speed FMCG beverage manufacturing, serial production lines suffer from **upstream blockage** (when a downstream conveyor fills up) and **downstream starvation** (when an upstream machine jams). Static spreadsheet averages hide these cascading stoppages—leading to inaccurate shift targets and suboptimal capital allocation.

---

## Mathematical & Engineering Formulation

- **Cycle Time vs. Service Rate:** Converts nominal station speeds (μ, batches/min, where 1 batch = 100 bottles) into deterministic processing cycle times (\(T_c = 1/\mu\)).
- **Finite Queuing Buffers (`simpy.Container`):** Models bounded Work-In-Progress (WIP) accumulation conveyors between consecutive stations (`Filler → Capper`, `Capper → Labeler`, `Labeler → Palletizer`).
- **Stochastic Reliability Modeling:** Simulates unplanned machine micro-stoppages and maintenance repairs using continuous **Exponential distributions** parameterized by **Mean Time To Failure (MTTF)** and **Mean Time To Repair (MTTR)**.
- **Monte Carlo Simulation:** Evaluates **200 independent 8-hour shifts (480 minutes each)** per scenario to capture both mean throughput and shift-to-shift output variance.

---

## Baseline Line Configuration

| Station | Nominal Speed (μ) | Cycle Time (\(T_c\)) | Baseline MTTF | Mean Repair Time (MTTR) | Role in Line |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **1. Filler** | 2.2 batches/min | 0.45 min | 45 min | 3.0 min | High-speed upstream feed |
| **2. Capper** | 2.0 batches/min | 0.50 min | 40 min | 3.5 min | Intermediate sealing |
| **3. Labeler** | **1.8 batches/min** | **0.56 min** | **25 min** | **5.0 min** | **Primary Bottleneck** |
| **4. Palletizer** | 2.1 batches/min | 0.48 min | 50 min | 2.5 min | End-of-line packaging |

---

## Key Engineering Results (200-Run Monte Carlo Simulation)

| Metric | Baseline (Buffer = 5 Batches) | Optimized (Buffer = 20 + Labeler PM) | Net Operational Impact |
| :--- | :---: | :---: | :---: |
| **Mean Shift Throughput** | `68,078 bottles` | `76,152 bottles` | **`+8,074 bottles/shift (+11.86%)`** |
| **Overall Equipment Effectiveness (OEE)** | `78.79%` | `88.14%` | **`+9.35%` (Surpasses 85% World-Class OEE)** |

### Key Takeaways

1. **Bottleneck Diagnosis:** Frequent micro-stoppages on the **Labeler** (`MTTF = 25 min`) rapidly saturate tight 5-batch accumulation conveyors, forcing upstream **Capper** and **Filler** stations into repeated blockage.
2. **Targeted Intervention:** Expanding inter-stage conveyor buffers (`5 → 20 batches`) paired with preventive maintenance on the Labeler (`MTTF: 25 → 45 min`) decouples station dependencies, lifting mean shift output by **11.86%** and eliminating severe low-output tail shifts (`< 60,000 bottles`).

---

## Repository Structure

```text
├── bottling_digital_twin.py                 # Core SimPy discrete-event simulation & Monte Carlo runner
├── Beverage_Bottling_Digital_Twin_Final.py  # Interactive 3D factory digital twin application
├── requirements.txt                         # Application dependencies
├── digital_twin_throughput_comparison.png   # 200-run throughput distribution chart (Baseline vs. Optimized)
└── README.md                                # Project documentation and engineering results
```

---

## How to Run Locally

1. Install required dependencies:

   ```bash
   pip install simpy numpy pandas matplotlib streamlit plotly
   ```

2. Run the original simulation:

   ```bash
   python bottling_digital_twin.py
   ```

3. Run the interactive 3D factory application:

   ```bash
   streamlit run Beverage_Bottling_Digital_Twin_Final.py
   ```

---

## Live Deployment

The interactive 3D factory application is deployed using Streamlit Community Cloud.

**Live application:** [Explore the Beverage Bottling Factory](https://abiramiastrophilia-beverage-bottling-digital-twin-final-lls3za.streamlit.app/)

---

## Future Extensions

- **Real-Time PLC/SCADA Integration:** Connecting live optical bottle counters and MES downtime logs via SQL/MQTT to initialize real-time buffer states (`init`) for rolling-horizon shift forecasting.
- **Technician Resource Constraints (`simpy.Resource`):** Modeling limited maintenance crew availability when simultaneous machine failures occur.
- **SKU Changeover Optimization (SMED):** Incorporating flavor/bottle-size changeover penalties to optimize batch sequencing.
