# Beverage Bottling Line Digital Twin

### Discrete-Event Simulation, Manufacturing Analytics & 3D Factory Visualisation

[**Live Factory Simulation**](https://abiramiastrophilia-beverage-bottling-digital-twin-final-lls3za.streamlit.app/)

## Overview

An interactive beverage bottling factory digital twin developed using Python, SimPy, Streamlit and Three.js.

The project combines discrete-event simulation, bottle-level production tracking, machine reliability modelling, technician dispatch, quality inspection, packaging and factory performance analytics.

The objective is to understand how machine failures, production delays, conveyor buffers and maintenance activities influence manufacturing throughput and operational performance.

## Main Features

- **3D Factory Environment:** Interactive factory layout with separate production, maintenance, quality, packaging and dispatch areas.
- **Bottle-Level Tracking:** Unique bottle IDs and individual production timestamps.
- **Discrete-Event Simulation:** SimPy-based modelling of production processes, queues and conveyor transportation.
- **Machine Reliability:** Random equipment failures and maintenance interruptions.
- **Technician Dispatch:** Shared technician resources, travel time, repair duration and machine recovery.
- **Quality Inspection:** Individual bottle rejection modelling.
- **Labour and Packaging:** Simulated labourers collecting finished bottles and moving them to packaging and dispatch.
- **Production Analytics:** Processing time, queue time, conveyor time, lead time and machine utilisation.
- **Interactive Playback:** Play, pause, reset, camera controls and adjustable simulation speed.

## Production Process

Bottle Infeed → Unscrambler → Rinser → Filling → Capping → Labelling → Quality Inspection → Case Packing → Dispatch

## Technology Stack

| Technology | Application |
|---|---|
| Python | Core programming |
| SimPy | Discrete-event simulation |
| Streamlit | Interactive application |
| Three.js | 3D factory visualisation |
| NumPy | Numerical computations |
| Pandas | Production data and event history |
| Plotly | Performance analytics |

## Manufacturing Performance Metrics

- Total bottles created
- Good and rejected bottles
- Bottle production lead time
- Processing time
- Queue waiting time
- Conveyor transportation time
- Machine breakdown frequency
- Repair and technician delay
- Machine busy time
- Cases packed and dispatched

## Earlier Research Module: Stochastic Bottleneck & OEE Optimisation

The repository also retains an earlier four-stage stochastic bottling-line simulation.

This research module models:

- Filler → Capper → Labeler → Palletizer
- Finite conveyor buffers
- Exponential machine failure and repair distributions
- Monte Carlo analysis across 200 independent 8-hour shifts
- Buffer sizing and preventive maintenance scenarios

### Earlier Research Results

| Metric | Baseline | Optimised |
|---|---:|---:|
| Mean shift throughput | 68,078 bottles | 76,152 bottles |
| OEE | 78.79% | 88.14% |

The earlier analysis reported an 11.86% improvement in mean throughput after increasing buffer capacity and improving labeler reliability.

These figures belong to the earlier four-stage research model and are not presented as measured results from the expanded 3D factory application.

## Project Structure

```text
beverage-bottling-line-digital-twin/
│
├── Beverage_Bottling_Digital_Twin_Final.py
├── requirements.txt
├── README.md
├── assets/
└── archive/
    ├── bottling_digital_twin.py
    └── previous_versions/
```

## Run Locally

Install the dependencies:

```bash
pip install -r requirements.txt
```

Run the application:

```bash
streamlit run Beverage_Bottling_Digital_Twin_Final.py
```

## Deployment

The interactive application is hosted using Streamlit Community Cloud.

[Open Live Factory Simulation](https://abiramiastrophilia-beverage-bottling-digital-twin-final-lls3za.streamlit.app/)

## Future Enhancements

- Real-time PLC/SCADA integration
- Predictive maintenance
- Production scheduling optimisation
- SKU changeover modelling
- Advanced bottleneck analysis
- Energy and carbon-emission monitoring
- Warehouse and dispatch optimisation

## Project Scope

This is a simulation-based digital twin prototype using illustrative assumptions. It is not connected to a live industrial production line or real PLC/SCADA systems.

