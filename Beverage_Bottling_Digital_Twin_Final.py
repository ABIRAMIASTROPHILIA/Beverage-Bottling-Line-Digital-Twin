"""
Beverage Bottling Plant - Final Portfolio Edition
------------------------------------------------
Each bottle is an individual SimPy entity. It waits in buffers, travels on
conveyors, receives machine processing, and can be delayed by breakdowns.
Technicians queue, travel to the failed machine, repair it, and return it
to service. All times are simulated factory minutes.

Final portfolio edition with an open-cutaway 3D factory environment.
"""

import time
import numpy as np
import pandas as pd
import simpy
import streamlit as st
import plotly.graph_objects as go
import streamlit.components.v1 as components


# ---------------------------------------------------------
# 1. FACTORY CONFIGURATION
# ---------------------------------------------------------

MACHINE_LIST = [
    ("unscrambler", "Bottle Unscrambler", 5, 0.34, 55, 3.0),
    ("rinser", "Bottle Rinser", 18, 0.38, 50, 3.0),
    ("filler", "Filling Machine", 31, 0.48, 45, 4.0),
    ("capper", "Capping Machine", 44, 0.36, 40, 3.5),
    ("labeler", "Labelling Machine", 57, 0.52, 25, 5.0),
    ("inspection", "Quality Inspection", 70, 0.32, 60, 2.5),
    ("packer", "Case Packer", 83, 0.55, 50, 3.0),
]

MACHINE_X = [item[2] for item in MACHINE_LIST]
MACHINE_KEYS = [item[0] for item in MACHINE_LIST]
MACHINE_NAMES = {item[0]: item[1] for item in MACHINE_LIST}

STATUS_COLORS = {
    "RUNNING": "#24a36a",
    "STARVED": "#7d8b98",
    "BLOCKED": "#e39a32",
    "WAITING TECH": "#a65bb5",
    "TECH EN ROUTE": "#e0b13b",
    "REPAIRING": "#d94b4b",
    "IDLE": "#6c879c",
}

BOTTLE_COLOR = "#168bd2"


# ---------------------------------------------------------
# 2. DISCRETE-EVENT FACTORY MODEL
# ---------------------------------------------------------

class BottlingDigitalTwin:
    """
    One bottle = one SimPy object moving through seven production stations.
    Each machine has one operator/machine process, a finite input buffer,
    cumulative operating time to failure, and a repair process.
    """

    def __init__(
        self,
        env,
        buffer_capacity=12,
        technicians=1,
        mttf_multiplier=1.0,
        mttr_multiplier=1.0,
        source_interval=0.65,
        conveyor_time=0.35,
        reject_probability=0.01,
        snapshot_interval=0.35,
        seed=42,
    ):
        self.env = env
        self.rng = np.random.default_rng(seed)
        self.buffer_capacity = buffer_capacity
        self.source_interval = source_interval
        self.conveyor_time = conveyor_time
        self.reject_probability = reject_probability
        self.snapshot_interval = snapshot_interval

        self.technicians = simpy.Resource(env, capacity=technicians)
        self.finished_goods_queue = simpy.Store(env)
        self.labourer_states = [
            {
                "id": n + 1, "x": 95.0, "y": 17.0 + n * 1.5,
                "state": "AT PACKING AREA",
                "from_x": 95.0, "to_x": 95.0,
                "from_y": 17.0 + n * 1.5, "to_y": 17.0 + n * 1.5,
                "move_start": 0.0, "move_end": 0.0, "bottle_id": None,
            }
            for n in range(2)
        ]
        self.packed_count = 0
        self.case_count = 0
        self.technician_states = [
            {
                "id": number + 1,
                "x": 4.0,
                "y": 2.2,
                "state": "AT MAINTENANCE BAY",
                "from_x": 4.0,
                "to_x": 4.0,
                "from_y": 2.2,
                "to_y": 2.2,
                "move_start": 0.0,
                "move_end": 0.0,
                "machine": None,
                "queue_wait": 0.0,
                "walking_time": 0.0,
                "repair_start": None,
                "repair_end": None,
                "repair_duration": 0.0,
            }
            for number in range(technicians)
        ]

        self.machine_queues = [
            simpy.Store(env, capacity=buffer_capacity)
            for _ in MACHINE_LIST
        ]
        self.conveyors = [
            simpy.Store(env, capacity=buffer_capacity)
            for _ in range(len(MACHINE_LIST) - 1)
        ]

        self.machine = {}
        for key, name, x, process_time, mttf, mttr in MACHINE_LIST:
            self.machine[key] = {
                "name": name,
                "x": x,
                "process_time": process_time,
                "mttf": mttf * mttf_multiplier,
                "mttr": mttr * mttr_multiplier,
                "uptime_left": self.rng.exponential(mttf * mttf_multiplier),
                "status": "STARVED",
                "busy_since": None,
                "busy_minutes": 0.0,
                "repair_minutes": 0.0,
                "failure_count": 0,
                "queue_minutes": 0.0,
                "last_bottle": None,
            }

        self.bottles = {}
        self.next_bottle_id = 1
        self.completed = []
        self.rejected = []
        self.events = []
        self.frames = []
        self.total_created = 0
        self.total_conveyor_minutes = 0.0

    def log_event(self, event_type, message, bottle_id=None, machine=None):
        self.events.append({
            "Time (min)": round(float(self.env.now), 2),
            "Event": event_type,
            "Bottle": bottle_id if bottle_id is not None else "-",
            "Machine": MACHINE_NAMES.get(machine, machine or "-"),
            "Details": message,
        })

    def new_bottle(self):
        bottle_id = self.next_bottle_id
        self.next_bottle_id += 1
        bottle = {
            "id": bottle_id,
            "created": float(self.env.now),
            "x": 1.0,
            "y": 7.0,
            "z": 0.70,
            "state": "RAW MATERIAL",
            "station": 0,
            "move_from": None,
            "move_to": None,
            "move_start": None,
            "move_end": None,
            "station_arrival": {},
            "station_start": {},
            "station_end": {},
            "process_minutes": 0.0,
            "queue_minutes": 0.0,
            "conveyor_minutes": 0.0,
        }
        self.bottles[bottle_id] = bottle
        self.total_created += 1
        self.log_event("BOTTLE CREATED", "Empty bottle released to infeed conveyor", bottle_id)
        return bottle

    def source_process(self):
        """Release individual empty bottles at a fixed arrival interval."""
        while True:
            bottle = self.new_bottle()
            bottle["state"] = "WAITING FOR UNSCRAMBLER"
            bottle["station"] = 0
            bottle["x"] = MACHINE_X[0] - 2.0
            bottle["station_arrival"][0] = float(self.env.now)
            yield self.machine_queues[0].put(bottle)
            yield self.env.timeout(self.source_interval)

    def technician_repair(self, machine_key, bottle):
        """Request a technician, account for walking and repair time."""
        machine = self.machine[machine_key]
        machine["status"] = "WAITING TECH"
        request_time = float(self.env.now)
        self.log_event(
            "BREAKDOWN",
            f"{machine['name']} stopped during bottle processing",
            bottle["id"], machine_key,
        )

        with self.technicians.request() as request:
            yield request
            queue_wait = float(self.env.now) - request_time

            machine["status"] = "TECH EN ROUTE"
            # Assign the technician who has just acquired the shared resource.
            technician = next(
                tech for tech in self.technician_states
                if tech["state"] == "AT MAINTENANCE BAY"
            )
            # Maintenance bay is at x=4; walking speed is 12 layout units/min.
            walking_time = abs(machine["x"] - 4.0) / 12.0
            technician["state"] = "WALKING TO MACHINE"
            technician["queue_wait"] = queue_wait
            technician["walking_time"] = walking_time
            technician["repair_start"] = None
            technician["repair_end"] = None
            technician["repair_duration"] = 0.0
            technician["from_x"] = 4.0
            technician["to_x"] = float(machine["x"])
            technician["from_y"] = 2.2
            technician["to_y"] = 7.0
            technician["move_start"] = float(self.env.now)
            technician["move_end"] = float(self.env.now) + walking_time
            technician["machine"] = machine_key

            self.log_event(
                "TECHNICIAN DISPATCHED",
                f"Technician {technician['id']} assigned; queue wait {queue_wait:.2f} min, "
                f"walking time {walking_time:.2f} min",
                bottle["id"], machine_key,
            )
            yield self.env.timeout(walking_time)

            technician["x"] = float(machine["x"])
            technician["state"] = "REPAIRING"
            machine["status"] = "REPAIRING"
            repair_time = float(self.rng.exponential(machine["mttr"]))
            repair_start = float(self.env.now)
            technician["repair_start"] = repair_start
            technician["repair_duration"] = repair_time
            technician["repair_end"] = repair_start + repair_time
            self.log_event(
                "REPAIR STARTED",
                f"Technician {technician['id']} reached machine; "
                f"repair estimate {repair_time:.2f} min",
                bottle["id"], machine_key,
            )
            yield self.env.timeout(repair_time)

            machine["repair_minutes"] += queue_wait + walking_time + repair_time
            machine["status"] = "RUNNING"
            machine["uptime_left"] = float(self.rng.exponential(machine["mttf"]))
            self.log_event(
                "REPAIR COMPLETED",
                f"Technician {technician['id']} restarted machine after "
                f"{self.env.now - repair_start:.2f} min repair",
                bottle["id"], machine_key,
            )

            # Technician returns to the maintenance bay before taking another call.
            technician["state"] = "RETURNING TO BASE"
            technician["from_x"] = float(machine["x"])
            technician["to_x"] = 4.0
            technician["from_y"] = 7.0
            technician["to_y"] = 2.2
            technician["move_start"] = float(self.env.now)
            technician["move_end"] = float(self.env.now) + walking_time
            yield self.env.timeout(walking_time)
            technician["x"] = 4.0
            technician["state"] = "AT MAINTENANCE BAY"
            technician["machine"] = None
            technician["repair_start"] = None
            technician["repair_end"] = None

    def process_one_bottle(self, machine_key, bottle):
        """Process one bottle; pause and resume if a breakdown occurs."""
        machine = self.machine[machine_key]
        remaining = machine["process_time"]
        total_processing = 0.0

        while remaining > 1e-9:
            machine["status"] = "RUNNING"

            # Machine fails after its remaining accumulated operating time.
            if machine["uptime_left"] <= remaining:
                run_time = max(0.0, machine["uptime_left"])
                if run_time > 0:
                    yield self.env.timeout(run_time)
                    remaining -= run_time
                    total_processing += run_time
                    machine["busy_minutes"] += run_time

                machine["uptime_left"] = 0.0
                machine["failure_count"] += 1
                yield self.env.process(self.technician_repair(machine_key, bottle))
            else:
                yield self.env.timeout(remaining)
                machine["uptime_left"] -= remaining
                total_processing += remaining
                machine["busy_minutes"] += remaining
                remaining = 0.0

        bottle["process_minutes"] += total_processing
        machine["last_bottle"] = bottle["id"]

    def machine_process(self, index):
        """One worker process per machine consumes bottles from its input queue."""
        machine_key = MACHINE_KEYS[index]
        machine = self.machine[machine_key]
        input_queue = self.machine_queues[index]

        while True:
            machine["status"] = "STARVED" if len(input_queue.items) == 0 else "IDLE"
            bottle = yield input_queue.get()

            machine["status"] = "RUNNING"
            bottle["state"] = "PROCESSING"
            bottle["station"] = index
            bottle["x"] = MACHINE_X[index]
            bottle["station_start"][index] = float(self.env.now)

            arrival = bottle["station_arrival"].get(index, float(self.env.now))
            queue_time = max(0.0, float(self.env.now) - arrival)
            bottle["queue_minutes"] += queue_time
            machine["queue_minutes"] += queue_time

            self.log_event(
                "PROCESS START",
                f"{machine['name']} started bottle; queue wait {queue_time:.2f} min",
                bottle["id"], machine_key,
            )

            yield self.env.process(self.process_one_bottle(machine_key, bottle))
            bottle["station_end"][index] = float(self.env.now)

            self.log_event(
                "PROCESS COMPLETE",
                f"{machine['name']} completed bottle in "
                f"{self.env.now - bottle['station_start'][index]:.2f} min "
                f"(including breakdown delays)",
                bottle["id"], machine_key,
            )

            if machine_key == "inspection":
                if self.rng.random() < self.reject_probability:
                    bottle["state"] = "REJECTED"
                    bottle["x"] = MACHINE_X[index]
                    self.rejected.append(self.make_bottle_result(bottle, "REJECTED"))
                    self.log_event(
                        "QUALITY REJECT",
                        "Bottle diverted to reject lane",
                        bottle["id"], machine_key,
                    )
                    continue

            if index == len(MACHINE_LIST) - 1:
                bottle["state"] = "WAITING FOR LABOURER"
                bottle["x"] = 87.0
                bottle["y"] = 7.0
                self.log_event(
                    "READY FOR COLLECTION",
                    "Finished bottle waiting at pack-out station for a labourer",
                    bottle["id"], machine_key,
                )
                yield self.finished_goods_queue.put(bottle)
            else:
                conveyor = self.conveyors[index]
                if len(conveyor.items) >= conveyor.capacity:
                    machine["status"] = "BLOCKED"
                    self.log_event(
                        "MACHINE BLOCKED",
                        "Downstream conveyor buffer is full",
                        bottle["id"], machine_key,
                    )
                yield conveyor.put(bottle)

    def labourer_process(self, labourer):
        """Collect finished bottles and carry them to finished-goods dispatch."""
        dispatch_x = 95.0
        dispatch_y = 17.0 + (labourer["id"] - 1) * 1.5
        line_x, line_y = 87.0, 7.0
        walk_speed = 18.0

        while True:
            bottle = yield self.finished_goods_queue.get()

            # Walk from dispatch to the pack-out station.
            labourer["state"] = "WALKING TO PACKER"
            labourer["from_x"], labourer["to_x"] = dispatch_x, line_x
            labourer["from_y"], labourer["to_y"] = dispatch_y, line_y
            labourer["move_start"] = float(self.env.now)
            walk_time = ((dispatch_x - line_x) ** 2 +
                         (dispatch_y - line_y) ** 2) ** 0.5 / walk_speed
            labourer["move_end"] = float(self.env.now) + walk_time
            self.log_event(
                "LABOURER DISPATCHED",
                f"Labourer {labourer['id']} walking to collect finished bottle",
                bottle["id"], "packer",
            )
            yield self.env.timeout(walk_time)

            # Pick up the bottle.
            labourer["x"], labourer["y"] = line_x, line_y
            labourer["state"] = "PICKING UP BOTTLE"
            labourer["bottle_id"] = bottle["id"]
            bottle["state"] = "BEING COLLECTED"
            yield self.env.timeout(0.18)
            self.log_event(
                "BOTTLE PICKED UP",
                f"Labourer {labourer['id']} picked up bottle from pack-out conveyor",
                bottle["id"], "packer",
            )

            # Carry it to the finished-goods pallet.
            labourer["state"] = "CARRYING TO DISPATCH"
            labourer["from_x"], labourer["to_x"] = line_x, dispatch_x
            labourer["from_y"], labourer["to_y"] = line_y, dispatch_y
            labourer["move_start"] = float(self.env.now)
            labourer["move_end"] = float(self.env.now) + walk_time
            bottle["state"] = "CARRIED BY LABOURER"
            yield self.env.timeout(walk_time)

            # Place bottle into a case.
            labourer["x"], labourer["y"] = dispatch_x, dispatch_y
            labourer["state"] = "PLACING IN CASE"
            yield self.env.timeout(0.22)
            bottle["state"] = "FINISHED"
            bottle["x"], bottle["y"] = 96.0, 18.0 + (self.packed_count % 6) * 0.35
            result = self.make_bottle_result(bottle, "GOOD")
            self.completed.append(result)
            self.packed_count += 1
            if self.packed_count % 12 == 0:
                self.case_count += 1
                self.log_event(
                    "CASE SEALED",
                    f"Case {self.case_count} sealed with 12 finished bottles",
                    bottle["id"], "packer",
                )
            self.log_event(
                "FINISHED GOODS DELIVERED",
                f"Labourer {labourer['id']} placed bottle in dispatch case; "
                f"lead time {result['Lead time (min)']:.2f} min",
                bottle["id"], "packer",
            )
            labourer["bottle_id"] = None
            labourer["state"] = "AT PACKING AREA"

    def conveyor_process(self, index):
        """Move bottles physically between two adjacent production stations."""
        conveyor = self.conveyors[index]
        next_queue = self.machine_queues[index + 1]
        from_x = MACHINE_X[index] + 3.0
        to_x = MACHINE_X[index + 1] - 2.0

        while True:
            bottle = yield conveyor.get()
            bottle["state"] = "ON CONVEYOR"
            bottle["move_from"] = from_x
            bottle["move_to"] = to_x
            bottle["move_start"] = float(self.env.now)
            bottle["move_end"] = float(self.env.now) + self.conveyor_time
            bottle["y"] = 7.0
            self.log_event(
                "CONVEYOR DEPARTURE",
                f"Bottle travelling from {MACHINE_NAMES[MACHINE_KEYS[index]]} "
                f"to {MACHINE_NAMES[MACHINE_KEYS[index + 1]]}",
                bottle["id"],
            )

            yield self.env.timeout(self.conveyor_time)
            bottle["conveyor_minutes"] += self.conveyor_time
            self.total_conveyor_minutes += self.conveyor_time
            bottle["station"] = index + 1
            bottle["x"] = to_x
            bottle["state"] = "WAITING IN BUFFER"
            bottle["station_arrival"][index + 1] = float(self.env.now)

            if len(next_queue.items) >= next_queue.capacity:
                self.log_event(
                    "BUFFER FULL",
                    f"Buffer before {MACHINE_NAMES[MACHINE_KEYS[index + 1]]} is full",
                    bottle["id"],
                )

            yield next_queue.put(bottle)
            self.log_event(
                "CONVEYOR ARRIVAL",
                f"Bottle arrived at {MACHINE_NAMES[MACHINE_KEYS[index + 1]]}",
                bottle["id"],
            )

    def bottle_position(self, bottle):
        """Calculate exact interpolated position on a moving conveyor."""
        if bottle["state"] == "CARRIED BY LABOURER":
            carrier = next(
                (person for person in self.labourer_states
                 if person["bottle_id"] == bottle["id"]),
                None,
            )
            if carrier is not None:
                fraction = min(1.0, max(0.0, (
                    self.env.now - carrier["move_start"]
                ) / max(1e-9, carrier["move_end"] - carrier["move_start"])))
                x = carrier["from_x"] + fraction * (carrier["to_x"] - carrier["from_x"])
                y = carrier["from_y"] + fraction * (carrier["to_y"] - carrier["from_y"])
                return x, y, 1.15
        if bottle["state"] == "ON CONVEYOR":
            start = bottle["move_start"]
            end = bottle["move_end"]
            if end > start:
                fraction = min(1.0, max(0.0, (self.env.now - start) / (end - start)))
                x = bottle["move_from"] + fraction * (bottle["move_to"] - bottle["move_from"])
                return x, 7.0, 1.05
        return bottle["x"], bottle["y"], bottle["z"]

    def snapshot_process(self):
        """Record real bottle and machine states at short simulation intervals."""
        while True:
            positions = []
            for bottle in self.bottles.values():
                if bottle["state"] in ("REJECTED", "FINISHED"):
                    continue
                x, y, z = self.bottle_position(bottle)
                positions.append({
                    "id": bottle["id"], "x": x, "y": y, "z": z,
                    "state": bottle["state"],
                })

            self.frames.append({
                "time": float(self.env.now),
                "bottles": positions,
                "statuses": {
                    key: data["status"] for key, data in self.machine.items()
                },
                "buffers": [len(q.items) for q in self.machine_queues[1:]],
                "conveyors": [len(c.items) for c in self.conveyors],
                "created": self.total_created,
                "completed": len(self.completed),
                "rejected": len(self.rejected),
                "events_count": len(self.events),
                "technicians": [
                    {
                        "id": tech["id"],
                        "x": (
                            tech["from_x"] +
                            min(1.0, max(0.0, (
                                self.env.now - tech["move_start"]
                            ) / max(1e-9, tech["move_end"] - tech["move_start"])))
                            * (tech["to_x"] - tech["from_x"])
                            if tech["state"] in ("WALKING TO MACHINE", "RETURNING TO BASE")
                            else tech["x"]
                        ),
                        "y": (
                            tech["from_y"] +
                            min(1.0, max(0.0, (
                                self.env.now - tech["move_start"]
                            ) / max(1e-9, tech["move_end"] - tech["move_start"])))
                            * (tech["to_y"] - tech["from_y"])
                            if tech["state"] in ("WALKING TO MACHINE", "RETURNING TO BASE")
                            else tech["y"]
                        ),
                        "z": 0.8,
                        "state": tech["state"],
                        "machine": tech["machine"],
                        "queue_wait": tech.get("queue_wait", 0.0),
                        "walking_time": tech.get("walking_time", 0.0),
                        "repair_start": tech.get("repair_start"),
                        "repair_end": tech.get("repair_end"),
                        "repair_duration": tech.get("repair_duration", 0.0),
                    }
                    for tech in self.technician_states
                ],
                "labourers": [
                    {
                        "id": person["id"],
                        "x": (
                            person["from_x"] +
                            min(1.0, max(0.0, (
                                self.env.now - person["move_start"]
                            ) / max(1e-9, person["move_end"] - person["move_start"])))
                            * (person["to_x"] - person["from_x"])
                            if person["state"] in (
                                "WALKING TO PACKER", "CARRYING TO DISPATCH"
                            ) else person["x"]
                        ),
                        "y": (
                            person["from_y"] +
                            min(1.0, max(0.0, (
                                self.env.now - person["move_start"]
                            ) / max(1e-9, person["move_end"] - person["move_start"])))
                            * (person["to_y"] - person["from_y"])
                            if person["state"] in (
                                "WALKING TO PACKER", "CARRYING TO DISPATCH"
                            ) else person["y"]
                        ),
                        "z": 0.85,
                        "state": person["state"],
                        "bottle_id": person["bottle_id"],
                    }
                    for person in self.labourer_states
                ],
                "packed_count": self.packed_count,
                "case_count": self.case_count,
            })
            yield self.env.timeout(self.snapshot_interval)

    def make_bottle_result(self, bottle, quality):
        finish = float(self.env.now)
        return {
            "Bottle ID": bottle["id"],
            "Quality": quality,
            "Start time (min)": round(bottle["created"], 2),
            "Finish time (min)": round(finish, 2),
            "Lead time (min)": round(finish - bottle["created"], 2),
            "Processing time (min)": round(bottle["process_minutes"], 2),
            "Queue time (min)": round(bottle["queue_minutes"], 2),
            "Conveyor time (min)": round(bottle["conveyor_minutes"], 2),
        }

    def start(self):
        self.env.process(self.source_process())
        for index in range(len(MACHINE_LIST)):
            self.env.process(self.machine_process(index))
        for index in range(len(MACHINE_LIST) - 1):
            self.env.process(self.conveyor_process(index))
        for labourer in self.labourer_states:
            self.env.process(self.labourer_process(labourer))
        self.env.process(self.snapshot_process())


# ---------------------------------------------------------
# 3. 3D FACTORY VISUALISATION
# ---------------------------------------------------------

def add_box(fig, x0, x1, y0, y1, z0, z1, color, name, opacity=1.0):
    x = [x0, x1, x1, x0, x0, x1, x1, x0]
    y = [y0, y0, y1, y1, y0, y0, y1, y1]
    z = [z0, z0, z0, z0, z1, z1, z1, z1]
    fig.add_trace(go.Mesh3d(
        x=x, y=y, z=z,
        i=[0, 0, 0, 4, 4, 4, 1, 2, 3, 0, 5, 6],
        j=[1, 2, 3, 5, 6, 7, 2, 3, 0, 4, 6, 7],
        k=[2, 3, 1, 6, 7, 5, 6, 7, 4, 5, 7, 4],
        color=color, opacity=opacity, name=name,
        hovertemplate=f"{name}<extra></extra>", showscale=False,
    ))


def add_station(fig, item, status):
    key, name, x, _, _, _ = item
    status_color = "#718391"
    # Stainless-steel equipment base and status strip.
    add_box(fig, x - 2.0, x + 2.0, 4.8, 9.2, 0.4, 2.7,
            "#aebbc4", name)
    add_box(fig, x - 1.6, x + 1.6, 5.2, 8.8, 2.7, 3.8,
            "#718391", f"{name} upper housing")
    add_box(fig, x - 2.0, x + 2.0, 4.7, 4.95, 0.45, 2.55,
            status_color, f"{name} status light")
    # Equipment-specific visible elements.
    if key == "filler":
        for dx in [-1.2, -0.4, 0.4, 1.2]:
            add_box(fig, x + dx - 0.12, x + dx + 0.12, 6.0, 8.0, 3.8, 4.7,
                    "#dce8ed", "Filling nozzle")
    elif key == "capper":
        add_box(fig, x - 1.0, x + 1.0, 5.8, 8.2, 3.8, 4.8,
                "#e2b64d", "Capping head")
    elif key == "labeler":
        add_box(fig, x - 1.5, x - 1.0, 8.9, 9.5, 2.4, 4.2,
                "#e3a04b", "Label roll")
    elif key == "inspection":
        add_box(fig, x - 1.5, x - 1.1, 5.0, 9.0, 3.7, 5.3,
                "#425b70", "Inspection sensor")
        add_box(fig, x + 1.1, x + 1.5, 5.0, 9.0, 3.7, 5.3,
                "#425b70", "Inspection sensor")
    elif key == "packer":
        add_box(fig, x - 1.2, x + 1.2, 5.4, 8.6, 3.8, 4.5,
                "#c79b62", "Carton packing head")

    fig.add_trace(go.Scatter3d(
        x=[x], y=[7], z=[5.8], mode="text", text=[name],
        textfont=dict(size=9, color="#18232c"),
        showlegend=False, hoverinfo="skip",
    ))


def draw_factory(frame, event_log=None):
    fig = go.Figure()

    # Floor, safety lines and main conveyor path.
    add_box(fig, 0, 100, 0, 24, -0.35, -0.15, "#dce4e9", "Large factory floor")

    # Industrial hall frame, roof trusses and overhead service pipes.
    for column_x in [0, 20, 40, 60, 80, 100]:
        for column_y in [0.5, 23.5]:
            add_box(fig, column_x - 0.3, column_x + 0.3,
                    column_y - 0.3, column_y + 0.3, 0, 10,
                    "#788c9a", "Factory structural column")
    add_box(fig, 0, 100, 0.2, 0.6, 9.6, 10.0, "#607887", "Roof girder")
    add_box(fig, 0, 100, 23.4, 23.8, 9.6, 10.0, "#607887", "Roof girder")
    for beam_x in [10, 30, 50, 70, 90]:
        add_box(fig, beam_x - 0.2, beam_x + 0.2, 0.5, 23.5,
                9.35, 9.65, "#8fa0aa", "Roof cross beam")
    for pipe_y in [2.0, 21.8]:
        add_box(fig, 0, 100, pipe_y - 0.12, pipe_y + 0.12,
                8.2, 8.45, "#6d9aab", "Overhead utility pipe")
    for light_x in [12, 32, 52, 72, 92]:
        add_box(fig, light_x - 1.4, light_x + 1.4, 10.5, 11.0,
                9.0, 9.15, "#f4e8b4", "Factory overhead light")
    for y in [3.0, 11.5, 13.5, 21.0]:
        fig.add_trace(go.Scatter3d(
            x=[0, 100], y=[y, y], z=[-0.08, -0.08],
            mode="lines", line=dict(color="#efc64a", width=3, dash="dash"),
            showlegend=False, hoverinfo="skip",
        ))

    # Continuous conveyor with side rails and rollers.
    add_box(fig, 0, 97, 6.0, 8.0, 0.25, 0.65, "#344653", "Main bottle conveyor")
    for x in np.arange(1, 97, 2.5):
        fig.add_trace(go.Scatter3d(
            x=[x], y=[6.2, 7.8], z=[0.72, 0.72],
            mode="markers", marker=dict(size=3, color="#a9b8c2"),
            showlegend=False, hoverinfo="skip",
        ))
    add_box(fig, 0, 97, 5.7, 5.9, 0.55, 1.15, "#8a9aa5", "Conveyor side rail")
    add_box(fig, 0, 97, 8.1, 8.3, 0.55, 1.15, "#8a9aa5", "Conveyor side rail")

    # Stations.
    for item in MACHINE_LIST:
        key = item[0]
        add_station(fig, item, frame["statuses"].get(key, "STARVED"))

    # Live bottle entities: marker positions come from the SimPy snapshot.
    bottles = frame["bottles"]
    if bottles:
        fig.add_trace(go.Scatter3d(
            x=[b["x"] for b in bottles],
            y=[b["y"] for b in bottles],
            z=[b["z"] for b in bottles],
            mode="markers",
            marker=dict(
                size=7, color=BOTTLE_COLOR, symbol="circle",
                line=dict(color="#eaf7ff", width=1),
            ),
            text=[f"Bottle {b['id']} | {b['state']}" for b in bottles],
            name="Individual bottles",
            hovertemplate="%{text}<extra></extra>",
        ))

    # Maintenance bay and live technician positions.
    add_box(fig, 1, 8, 1.0, 3.5, 0.0, 2.2, "#657d8d", "Maintenance bay")
    techs = frame.get("technicians", [])
    if techs:
        fig.add_trace(go.Scatter3d(
            x=[tech["x"] for tech in techs],
            y=[tech["y"] for tech in techs],
            z=[tech["z"] for tech in techs],
            mode="markers+text",
            marker=dict(size=9, color="#e0a52b", symbol="diamond",
                        line=dict(color="#fff4d6", width=1)),
            text=[f"Tech {tech['id']}" for tech in techs],
            textposition="top center",
            customdata=[
                f"{tech['state']} | {MACHINE_NAMES.get(tech['machine'], 'Maintenance bay')}"
                for tech in techs
            ],
            hovertemplate="%{customdata}<extra></extra>",
            name="Maintenance technicians",
            showlegend=False,
        ))

    # Raw-material storage racks.
    for rack_x in [8, 14, 20]:
        add_box(fig, rack_x - 1.0, rack_x + 1.0, 16.0, 21.0,
                0.0, 0.35, "#5d7180", "Raw bottle storage rack")
        for level in [1.0, 2.0, 3.0]:
            add_box(fig, rack_x - 0.9, rack_x + 0.9, 16.2, 20.8,
                    level, level + 0.15, "#9aabb5", "Storage rack shelf")

    # Finished-goods pallet, stacked cases, loading dock and a forklift.
    add_box(fig, 88, 99, 15.0, 22.0, 0.0, 0.35, "#765a3d", "Finished goods pallet")
    for stack in range(3):
        x0 = 89 + stack * 3.0
        add_box(fig, x0, x0 + 2.0, 16.0, 19.0, 0.4, 1.4,
                "#c99c62", f"Finished case stack {stack + 1}")
        add_box(fig, x0, x0 + 2.0, 16.0, 19.0, 1.45, 2.45,
                "#c99c62", f"Finished case stack {stack + 1}")
    add_box(fig, 96, 99, 11.0, 14.0, 0.0, 2.0, "#d7a33c", "Forklift body")
    add_box(fig, 98.5, 99.0, 11.0, 14.0, 0.0, 3.0, "#333f48", "Forklift mast")
    add_box(fig, 72, 80, 1.0, 3.5, 0.0, 1.4, "#bd6a6a", "Reject bin")
    fig.add_trace(go.Scatter3d(
        x=[86, 98, 98], y=[10.5, 10.5, 22.0], z=[-0.05, -0.05, -0.05],
        mode="lines", line=dict(color="#e5b23f", width=5, dash="dash"),
        showlegend=False, hoverinfo="skip",
    ))

    fig.update_layout(
        title=f"Factory simulation time: {frame['time']:.1f} minutes",
        height=650,
        margin=dict(l=0, r=0, t=55, b=0),
        paper_bgcolor="#eef3f6",
        scene=dict(
            xaxis=dict(visible=False, range=[0, 100]),
            yaxis=dict(visible=False, range=[0, 24]),
            zaxis=dict(visible=False, range=[-1, 11]),
            aspectmode="manual",
            aspectratio=dict(x=3.0, y=0.95, z=0.75),
            camera=dict(eye=dict(x=1.45, y=1.8, z=1.0)),
            bgcolor="#eef3f6",
        ),
        showlegend=False,
    )
    return fig




def human_figure_traces(people, color, label_prefix):
    """Draw simplified 3D human figures with a head, torso, arms and legs."""
    body_x, body_y, body_z = [], [], []
    head_x, head_y, head_z = [], [], []
    labels = []
    for person in people:
        x, y, z = person["x"], person["y"], person.get("z", 0.85)
        body_x.extend([x, x, None, x - 0.32, x + 0.32, None,
                       x, x - 0.22, None, x, x + 0.22, None])
        body_y.extend([y, y, None, y, y, None, y, y, None, y, y, None])
        body_z.extend([z, z + 0.85, None, z + 0.62, z + 0.62, None,
                       z, z - 0.45, None, z, z - 0.45, None])
        head_x.append(x)
        head_y.append(y)
        head_z.append(z + 1.08)
        labels.append(f"{label_prefix} {person['id']}: {person.get('state', '')}")

    body = go.Scatter3d(
        x=body_x, y=body_y, z=body_z, mode="lines",
        line=dict(color=color, width=7), name=f"{label_prefix} bodies",
        hoverinfo="skip",
    )
    heads = go.Scatter3d(
        x=head_x, y=head_y, z=head_z, mode="markers",
        marker=dict(size=6, color="#e4b58e",
                    line=dict(color="#463a33", width=1)),
        text=labels, hovertemplate="%{text}<extra></extra>",
        name=f"{label_prefix} heads",
    )
    return body, heads


def make_bottle_mesh(bottles, with_caps=False):
    """Create actual small 3D bottle geometry at the current bottle coordinates."""
    sides = 8
    xs, ys, zs = [], [], []
    ii, jj, kk = [], [], []

    for bottle in bottles:
        x0, y0, z0 = bottle["x"], bottle["y"], bottle["z"]
        if with_caps:
            rings = [(0.0, 0.105), (0.10, 0.105)]
        else:
            rings = [
                (0.00, 0.19),
                (0.48, 0.19),
                (0.57, 0.09),
                (0.77, 0.09),
                (0.80, 0.105),
            ]

        base = len(xs)
        for height, radius in rings:
            for side in range(sides):
                angle = 2 * np.pi * side / sides
                xs.append(x0 + radius * np.cos(angle))
                ys.append(y0 + radius * np.sin(angle))
                zs.append(z0 + height)

        # Join each ring to the next with triangular faces.
        for ring in range(len(rings) - 1):
            for side in range(sides):
                a = base + ring * sides + side
                b = base + ring * sides + (side + 1) % sides
                c = base + (ring + 1) * sides + side
                d = base + (ring + 1) * sides + (side + 1) % sides
                ii.extend([a, b])
                jj.extend([b, d])
                kk.extend([c, c])

        # Close the bottle bottom and top surfaces.
        bottom_center = len(xs)
        xs.append(x0)
        ys.append(y0)
        zs.append(z0 + rings[0][0])
        top_center = len(xs)
        xs.append(x0)
        ys.append(y0)
        zs.append(z0 + rings[-1][0])

        for side in range(sides):
            a = base + side
            b = base + (side + 1) % sides
            ii.append(bottom_center)
            jj.append(b)
            kk.append(a)

            a = base + (len(rings) - 1) * sides + side
            b = base + (len(rings) - 1) * sides + (side + 1) % sides
            ii.append(top_center)
            jj.append(a)
            kk.append(b)

    return go.Mesh3d(
        x=xs, y=ys, z=zs, i=ii, j=jj, k=kk,
        color="#45a9df" if not with_caps else "#e5b64c",
        opacity=0.96,
        flatshading=True,
        name="Bottle bodies" if not with_caps else "Bottle caps",
        hoverinfo="skip",
        showscale=False,
    )


def make_pallet_bottles(count, with_caps=False):
    """Place completed bottles visibly on the dispatch pallet in rows."""
    positions = []
    for number in range(count):
        row = number // 12
        slot = number % 12
        x = 89.4 + (slot % 4) * 0.55
        y = 15.8 + (slot // 4) * 0.72
        z = 2.55 + row * 0.92
        positions.append({"x": x, "y": y, "z": z})
    return make_bottle_mesh(positions, with_caps=with_caps)


def make_live_3d_animation(frames):
    """
    Build a browser-side Plotly 3D animation.
    The moving bottle and technician coordinates come directly from SimPy snapshots.
    The animation is played by Plotly in the browser, not by rerunning Streamlit.
    """
    first = frames[0]
    fig = go.Figure()

    # Reuse the factory's static geometry, then remove its dynamic bottle/technician traces.
    static_fig = draw_factory(first)
    for trace in static_fig.data:
        if trace.name not in ("Individual bottles", "Maintenance technicians"):
            fig.add_trace(trace)

    # Dynamic bottles: one trace is updated in every animation frame.
    bottle_trace = make_bottle_mesh(first["bottles"], with_caps=False)
    fig.add_trace(bottle_trace)
    bottle_trace_index = len(fig.data) - 1

    cap_trace = make_bottle_mesh(first["bottles"], with_caps=True)
    fig.add_trace(cap_trace)
    cap_trace_index = len(fig.data) - 1

    fig.add_trace(make_pallet_bottles(first.get("packed_count", 0), False))
    pallet_body_index = len(fig.data) - 1
    fig.add_trace(make_pallet_bottles(first.get("packed_count", 0), True))
    pallet_caps_index = len(fig.data) - 1

    # Dynamic machine status lamps, one marker per machine.
    status_trace = go.Scatter3d(
        x=MACHINE_X,
        y=[4.4] * len(MACHINE_X),
        z=[2.0] * len(MACHINE_X),
        mode="markers",
        marker=dict(
            size=8,
            color=[STATUS_COLORS.get(first["statuses"][k], "#7d8b98")
                   for k in MACHINE_KEYS],
            line=dict(color="white", width=1),
        ),
        text=[f"{MACHINE_NAMES[k]}: {first['statuses'][k]}" for k in MACHINE_KEYS],
        name="Live machine status",
        hovertemplate="%{text}<extra></extra>",
    )
    fig.add_trace(status_trace)
    status_trace_index = len(fig.data) - 1

    # Dynamic technician positions.
    techs = first.get("technicians", [])
    technician_body, technician_heads = human_figure_traces(
        techs, "#d08b22", "Technician"
    )
    fig.add_trace(technician_body)
    technician_body_index = len(fig.data) - 1
    fig.add_trace(technician_heads)
    technician_heads_index = len(fig.data) - 1

    first_labourers = first.get("labourers", [])
    labour_body, labour_heads = human_figure_traces(
        first_labourers, "#176b55", "Labourer"
    )
    fig.add_trace(labour_body)
    labour_body_index = len(fig.data) - 1
    fig.add_trace(labour_heads)
    labour_heads_index = len(fig.data) - 1

    plot_frames = []
    for index, frame in enumerate(frames):
        bottles = frame["bottles"]
        techs = frame.get("technicians", [])

        moving_bottles = make_bottle_mesh(bottles, with_caps=False)
        moving_caps = make_bottle_mesh(bottles, with_caps=True)
        packed_bodies_now = make_pallet_bottles(frame.get("packed_count", 0), False)
        packed_caps_now = make_pallet_bottles(frame.get("packed_count", 0), True)
        status_lamps = go.Scatter3d(
            x=MACHINE_X,
            y=[4.4] * len(MACHINE_X),
            z=[2.0] * len(MACHINE_X),
            mode="markers",
            marker=dict(
                size=8,
                color=[STATUS_COLORS.get(frame["statuses"][k], "#7d8b98")
                       for k in MACHINE_KEYS],
                line=dict(color="white", width=1),
            ),
            text=[f"{MACHINE_NAMES[k]}: {frame['statuses'][k]}"
                  for k in MACHINE_KEYS],
            hovertemplate="%{text}<extra></extra>",
        )
        moving_technician_body, moving_technician_heads = human_figure_traces(
            techs, "#d08b22", "Technician"
        )

        labourers_now = frame.get("labourers", [])
        moving_labour_body, moving_labour_heads = human_figure_traces(
            labourers_now, "#176b55", "Labourer"
        )

        plot_frames.append(go.Frame(
            name=str(index),
            data=[
                moving_bottles, moving_caps, packed_bodies_now, packed_caps_now,
                status_lamps, moving_technician_body, moving_technician_heads,
                moving_labour_body, moving_labour_heads,
            ],
            traces=[
                bottle_trace_index, cap_trace_index, pallet_body_index, pallet_caps_index,
                status_trace_index, technician_body_index, technician_heads_index,
                labour_body_index, labour_heads_index,
            ],
            layout=go.Layout(
                title=f"Live factory simulation | {frame['time']:.1f} simulated minutes"
            ),
        ))

    fig.frames = plot_frames
    fig.update_layout(
        title=f"Live factory simulation | {first['time']:.1f} simulated minutes",
        height=690,
        margin=dict(l=0, r=0, t=55, b=0),
        paper_bgcolor="#eef3f6",
        scene=dict(
            xaxis=dict(visible=False, range=[0, 100]),
            yaxis=dict(visible=False, range=[0, 24]),
            zaxis=dict(visible=False, range=[-1, 11]),
            aspectmode="manual",
            aspectratio=dict(x=3.0, y=0.95, z=0.75),
            camera=dict(eye=dict(x=1.45, y=1.8, z=1.0)),
            bgcolor="#eef3f6",
        ),
        showlegend=False,
        updatemenus=[{
            "type": "buttons",
            "showactive": False,
            "x": 0.02,
            "y": 1.12,
            "buttons": [
                {
                    "label": "PLAY",
                    "method": "animate",
                    "args": [None, {
                        "frame": {"duration": 100, "redraw": True},
                        "transition": {"duration": 0},
                        "fromcurrent": True,
                        "mode": "immediate",
                    }],
                },
                {
                    "label": "PAUSE",
                    "method": "animate",
                    "args": [[None], {
                        "frame": {"duration": 0, "redraw": False},
                        "mode": "immediate",
                        "transition": {"duration": 0},
                    }],
                },
            ],
        }],
        sliders=[{
            "active": 0,
            "x": 0.12,
            "y": 0.02,
            "len": 0.82,
            "currentvalue": {"prefix": "Simulation frame: "},
            "steps": [{
                "label": str(i),
                "method": "animate",
                "args": [[str(i)], {
                    "frame": {"duration": 0, "redraw": True},
                    "mode": "immediate",
                    "transition": {"duration": 0},
                }],
            } for i in range(len(plot_frames))],
        }],
    )
    return fig


def render_browser_animation(frames):
    """Render the recorded SimPy frames in a rebuilt, open-cutaway factory."""
    import json

    frame_json = json.dumps(frames, separators=(",", ":"))
    machine_json = json.dumps([
        {"key": key, "name": name, "x": x}
        for key, name, x, *_ in MACHINE_LIST
    ], separators=(",", ":"))

    html = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#101820;font-family:Arial,sans-serif}
#scene{position:absolute;inset:0;background:linear-gradient(#b9cbd2,#dce5e7)}
#scene canvas{display:block;width:100%;height:100%}
#hud{position:absolute;top:12px;left:14px;z-index:5;color:#f5f8fa;background:rgba(12,23,31,.91);padding:12px 15px;border:1px solid #647680;border-radius:10px;min-width:270px;box-shadow:0 6px 22px #0b172455}
#hud strong{font-size:15px;letter-spacing:.8px}#stats{font-size:12px;color:#d9e4e9;margin-top:7px;line-height:1.7}
#hint{position:absolute;right:14px;top:12px;z-index:5;color:#f1f5f7;background:rgba(12,22,30,.86);padding:9px 12px;border-radius:8px;font-size:11px}
#maintenance{position:absolute;right:14px;top:54px;z-index:5;color:#fff;background:rgba(12,22,30,.93);padding:12px 14px;border:1px solid #647680;border-radius:9px;min-width:245px;max-width:320px;font-size:12px;line-height:1.6;box-shadow:0 5px 20px #17232a55}
#maintenance b{color:#ffce73}#repairdetails{margin-top:6px}
#legend{position:absolute;left:14px;bottom:94px;z-index:5;color:#eef5f7;background:rgba(12,22,30,.88);padding:9px 12px;border-radius:8px;font-size:11px;line-height:1.8}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
#controls{position:absolute;left:14px;right:14px;bottom:12px;z-index:5;display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:rgba(12,22,30,.96);padding:10px 12px;border:1px solid #647680;border-radius:10px;color:#f3f6f8;box-shadow:0 5px 20px #17232a55}
button{background:#147e5c;color:white;border:0;border-radius:6px;padding:9px 12px;font-weight:bold;cursor:pointer}button.secondary{background:#435762}button.view{background:#31566b}button.active{outline:2px solid #b5ead6}input[type=range]{flex:1;min-width:120px;accent-color:#32b98a}#clock{font-size:12px;white-space:nowrap;color:#dce7ed;min-width:105px}select{background:#263944;color:white;border:1px solid #71818a;border-radius:5px;padding:8px}
#zonekey{position:absolute;left:50%;top:12px;transform:translateX(-50%);z-index:4;display:flex;gap:7px;flex-wrap:wrap;justify-content:center;max-width:55%}
.zone{font-size:10px;letter-spacing:.5px;color:#eef5f7;background:#263b46dd;border:1px solid #82939b;padding:6px 9px;border-radius:5px}
@media(max-width:800px){#maintenance{top:120px;right:8px;max-width:210px}#hint{display:none}#zonekey{top:auto;bottom:90px;max-width:45%;left:auto;right:8px;transform:none}.zone{font-size:9px;padding:4px 6px}#hud{left:8px;top:8px;min-width:210px}}
</style></head><body>
<div id="scene"></div>
<div id="hud"><strong>BEVERAGE BOTTLING PLANT</strong><div id="stats">Preparing production floor…</div></div>
<div id="zonekey"><span class="zone">INFEED</span><span class="zone">PROCESSING</span><span class="zone">QUALITY</span><span class="zone">PACKING</span><span class="zone">DISPATCH</span></div>
<div id="hint">Drag: orbit · Wheel: zoom · Right-drag: pan</div>
<div id="maintenance"><b>MAINTENANCE & REPAIR CONTROL</b><div id="repairdetails">No active maintenance calls</div></div>
<div id="legend"><span class="dot" style="background:#19a4d8"></span>Bottles &nbsp; <span class="dot" style="background:#159b68"></span>Labourers<br><span class="dot" style="background:#1766b2"></span>Technicians &nbsp; <span class="dot" style="background:#e24c43"></span>Machine fault</div>
<div id="controls"><button id="play">PAUSE</button><button id="reset" class="secondary">RESET</button><button class="view active" id="viewAll">Whole plant</button><button class="view" id="viewLine">Production line</button><button class="view" id="viewMaint">Maintenance</button><button class="view" id="viewDispatch">Dispatch</button><button class="secondary" id="roofToggle">Show roof</button><button class="secondary" id="fullScreen">Full screen</button><label for="speed">Playback speed</label><select id="speed"><option value="0.25">Quarter speed</option><option value="0.5">Half speed</option><option value="1" selected>Normal speed</option><option value="2">Double speed</option><option value="4">Four times</option><option value="8">Eight times</option></select><input id="timeline" type="range" min="0" value="0" step="1"><span id="clock">0.0 min</span></div>
<script src="https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js"></script>
<script>
const FRAMES=__FRAME_DATA__, MACHINES=__MACHINE_DATA__;
const mount=document.getElementById('scene');
if(!window.THREE){mount.innerHTML='<div style="padding:30px;color:#fff">Three.js could not load. Check your internet connection and reload this page.</div>';throw new Error('Three.js unavailable');}
const scene=new THREE.Scene();scene.background=new THREE.Color(0x87979c);scene.fog=new THREE.Fog(0x87979c,175,310);
const camera=new THREE.PerspectiveCamera(43,mount.clientWidth/mount.clientHeight,.1,700);camera.position.set(62,43,112);
const renderer=new THREE.WebGLRenderer({antialias:true,powerPreference:'high-performance'});renderer.setPixelRatio(Math.min(devicePixelRatio,1.8));renderer.setSize(mount.clientWidth,mount.clientHeight);renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;renderer.outputEncoding=THREE.sRGBEncoding;mount.appendChild(renderer.domElement);
const controls=new THREE.OrbitControls(camera,renderer.domElement);controls.target.set(54,2.8,8);controls.enableDamping=true;controls.dampingFactor=.065;controls.maxPolarAngle=Math.PI*.49;controls.minDistance=18;controls.maxDistance=210;
scene.add(new THREE.HemisphereLight(0xeaf5ff,0x46504f,1.05));
const sun=new THREE.DirectionalLight(0xfff0d8,1.15);sun.position.set(-35,95,65);sun.castShadow=true;sun.shadow.mapSize.set(2048,2048);sun.shadow.camera.left=-125;sun.shadow.camera.right=125;sun.shadow.camera.top=110;sun.shadow.camera.bottom=-110;scene.add(sun);
const fillLight=new THREE.DirectionalLight(0xd6eaff,.42);fillLight.position.set(95,45,-45);scene.add(fillLight);
function mat(c,r=.72,m=0){return new THREE.MeshStandardMaterial({color:c,roughness:r,metalness:m})}
const M={floor:mat(0x687477,.94,.04),floorLight:mat(0x899795,.92,.03),steel:mat(0x43545e,.42,.7),dark:mat(0x253640,.5,.6),stainless:mat(0xb9c5ca,.25,.82),blue:mat(0x287b9a,.38,.45),white:mat(0xe7ebeb,.48,.12),glass:new THREE.MeshStandardMaterial({color:0x91c9dc,transparent:true,opacity:.25,roughness:.15,metalness:.1}),yellow:mat(0xf0bd35),orange:mat(0xe88b28),belt:mat(0x252e32,.9),green:mat(0x18865b),red:mat(0xd94b43),wood:mat(0x987044),concrete:mat(0x727d80),bluePPE:mat(0x1763a9),greenPPE:mat(0x168b61),skin:mat(0xc88e6b),black:mat(0x202a30)};
function box(p,x,y,z,w,h,d,m,opts={}){const o=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),m);o.position.set(x,y,z);o.castShadow=true;o.receiveShadow=true;if(opts.rotation)o.rotation.set(...opts.rotation);p.add(o);return o}
function cyl(p,x,y,z,r1,r2,h,m,seg=18){const o=new THREE.Mesh(new THREE.CylinderGeometry(r1,r2,h,seg),m);o.position.set(x,y,z);o.castShadow=true;o.receiveShadow=true;p.add(o);return o}
function rod(p,a,b,r,m){const A=new THREE.Vector3(...a),B=new THREE.Vector3(...b),d=new THREE.Vector3().subVectors(B,A);const o=new THREE.Mesh(new THREE.CylinderGeometry(r,r,d.length(),10),m);o.position.copy(A).add(B).multiplyScalar(.5);o.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),d.normalize());o.castShadow=true;p.add(o);return o}
function label(text,x,y,z,w=8){const c=document.createElement('canvas');c.width=512;c.height=128;const q=c.getContext('2d');q.fillStyle='#182b35';q.fillRect(0,0,512,128);q.fillStyle='#f6fbfd';q.font='bold 36px Arial';q.textAlign='center';q.fillText(text,256,78);const t=new THREE.CanvasTexture(c);const o=new THREE.Mesh(new THREE.PlaneGeometry(w,2),new THREE.MeshBasicMaterial({map:t,transparent:true,side:THREE.DoubleSide}));o.position.set(x,y,z);scene.add(o);return o}
// FACTORY ARCHITECTURE: larger 118 x 58 m plant with cutaway front and separate roof toggle.
box(scene,54,-.8,9,122,1.5,62,M.floor);
// epoxy floor panels and marked operating zones
box(scene,12,.015,7,27,.035,43,mat(0x778f86,.96,.02));box(scene,52,.018,7,51,.04,43,mat(0x899596,.96,.02));box(scene,91,.02,7,25,.045,43,mat(0x9b9988,.96,.02));
// floor grid joints, pedestrian paths, forklift route and yellow safety boundaries
for(let x=-4;x<114;x+=8)box(scene,x,.025,8,.045,.025,55,mat(0x7d898a));
for(let z=-17;z<36;z+=6)box(scene,54,.026,z,120,.025,.045,mat(0x7d898a));
for(let x=1;x<109;x+=3){box(scene,x,.045,-17,.11,.035,4,M.yellow);box(scene,x,.045,35,.11,.035,4,M.yellow)}
box(scene,54,.06,27,112,.08,4,mat(0xd5bd72));
for(let x=0;x<112;x+=8){rod(scene,[x,.12,24.8],[x,.95,24.8],.07,M.orange);rod(scene,[x,.12,29.2],[x,.95,29.2],.07,M.orange)}
// rear wall with translucent clerestory windows; front wall intentionally cut away for viewing
const shell=new THREE.Group();scene.add(shell);
box(shell,54,4.5,-21,122,9,.8,M.white);for(let x=-2;x<112;x+=12){box(shell,x,7.1,-20.5,9,3.6,.12,M.glass);box(shell,x,9.05,-20.45,9,.16,.18,M.steel)}
box(shell,-7,4.2,8,.8,8,58,M.white);box(shell,115,4.2,8,.8,8,58,M.white);
for(let z=-17;z<34;z+=10){box(shell,-6.5,7.2,z,.22,7,.22,M.steel);box(shell,114.5,7.2,z,.22,7,.22,M.steel)}
// loading dock back panels and high industrial doors
for(let x of [91,103]){box(shell,x,4,-20.35,8,7,.25,M.dark);for(let y=1;y<7;y+=.65)box(shell,x,y,-20.15,7.5,.07,.08,M.stainless)}
// roof structure: exposed trusses always present; translucent roof panels hidden initially
const roofFrame=new THREE.Group();scene.add(roofFrame);const roofPanels=new THREE.Group();scene.add(roofPanels);roofFrame.visible=false;
for(let x=-4;x<=112;x+=12){rod(roofFrame,[x,9,-21],[x,15,8],.23,M.steel);rod(roofFrame,[x,15,8],[x,9,38],.23,M.steel);rod(roofFrame,[x,9,-21],[x+12,9,-21],.13,M.steel);rod(roofFrame,[x,15,8],[x+12,15,8],.15,M.steel);rod(roofFrame,[x,9,38],[x+12,9,38],.13,M.steel)}
for(let z of [-16,-5,8,21,34])rod(roofFrame,[-5,14.8,z],[115,14.8,z],.12,M.steel);
box(roofPanels,54,15.35,8,122,.38,60,new THREE.MeshStandardMaterial({color:0x8498a2,transparent:true,opacity:.58,roughness:.55,metalness:.18,side:THREE.DoubleSide}));
for(let x=2;x<110;x+=22)box(roofPanels,x,15.58,8,13,.08,8,new THREE.MeshStandardMaterial({color:0xbde0e9,transparent:true,opacity:.42,side:THREE.DoubleSide}));roofPanels.visible=false;
// overhead light fittings, cable ladders, compressed-air and water lines
for(let x=4;x<108;x+=14){box(scene,x,13.3,7,5,.18,1.25,mat(0xfff0c8,.25));box(scene,x,13.18,7,4.3,.08,.8,mat(0xf8f7e9,.2));}
for(let z of [-13,-9,19,23]){rod(scene,[-3,12.2,z],[112,12.2,z],.12,M.stainless);for(let x=8;x<110;x+=20)rod(scene,[x,12.2,z],[x,11.4,z],.055,M.steel)}
// utility tanks, pumps and water treatment corner
for(let x of [4,9,14]){cyl(scene,x,3.0,-12,1.35,1.35,5.6,M.stainless,24);cyl(scene,x,5.85,-12,1.25,1.25,.22,M.dark,24);cyl(scene,x,0.45,-12,1.25,1.25,.35,M.steel,24);rod(scene,[x,5.9,-12],[x,7.2,-12],.08,M.stainless)}
label('WATER TREATMENT & UTILITIES',10,8,-15,15);
// maintenance workshop: workbench, tool cabinets, spare parts and service bay
box(scene,8,.35,-2,18,.7,9,mat(0x747f82));box(scene,8,1.35,-5,12,1.3,1.4,M.steel);for(let x=3;x<14;x+=2.5){box(scene,x,2.3,-5,1.7,.55,1.2,M.dark);box(scene,x,2.62,-4.25,.45,.1,.12,M.orange)}
for(let x=1;x<16;x+=3){box(scene,x,3.1,2,2.3,5.6,.35,M.blue);for(let y=1;y<5;y+=1.3)box(scene,x,y,2.22,2.0,.12,.08,M.stainless)}
label('MAINTENANCE WORKSHOP',8,8,4,13);
// main infeed and production conveyors, roller detail, side rails
box(scene,51,1.05,7,103,.55,4.2,M.belt);for(let x=1;x<102;x+=1.6){cyl(scene,x,.76,4.85,.22,.22,.32,M.steel,10);cyl(scene,x,.76,9.15,.22,.22,.32,M.steel,10)}
box(scene,51,1.38,4.78,103,.3,.18,M.stainless);box(scene,51,1.38,9.22,103,.3,.18,M.stainless);
// short accumulation conveyor sections and buffer lanes between machine groups
for(let x of [24,39,53,68]){box(scene,x,1.0,13,10,.45,2.2,M.belt);for(let r=0;r<5;r++)cyl(scene,x-4+r*2,.74,11.85,.18,.18,.25,M.steel,10);box(scene,x,1.32,11.8,10,.2,.12,M.stainless);box(scene,x,1.32,14.2,10,.2,.12,M.stainless)}
label('BOTTLE INFEED',5,6,12,9);label('PROCESSING LINE',49,7,-1,13);label('PACK-OUT & PALLETISING',91,7,14,15);
// distinctive machine-specific equipment, not repeated generic boxes
const machineGroups={};
MACHINES.forEach((m,i)=>{const g=new THREE.Group();scene.add(g);machineGroups[m.key]=g;const x=m.x;
// guarded stainless base, machine frame, clear safety doors and status stack
box(g,x,1.45,7,8.8,.75,7.4,M.dark);box(g,x,2.55,7,7.8,1.65,6.5,i===2?M.stainless:M.blue);box(g,x,3.45,7,7.4,.12,6.1,M.steel);
for(let dx of [-3.5,3.5])for(let dz of [-2.8,2.8])box(g,x+dx,2.8,7+dz,.22,3.1,.22,M.stainless);
for(let dx of [-2.2,2.2])box(g,x+dx,2.8,4.18,.08,2.3,.08,M.glass);
box(g,x+3.9,2.1,3.2,.9,1.7,.7,M.dark);box(g,x+3.9,2.35,2.82,.58,.52,.06,mat(0x162b35,.2));
const lamp=cyl(g,x+3.9,3.35,3.2,.2,.2,.25,M.green,12);lamp.rotation.x=Math.PI/2;g.userData.lamp=lamp;
// visible motors and feet
for(let dx of [-2.7,2.7]){box(g,x+dx,.78,7,1.0,.55,1.1,M.steel);cyl(g,x+dx,1.65,10.1,.48,.48,.85,M.dark,16)}
if(m.key==='unscrambler'){cyl(g,x,4.1,7,2.3,2.3,1.0,M.stainless,32);cyl(g,x,4.65,7,1.8,1.8,.12,M.dark,32);for(let a=0;a<12;a++){const an=a*Math.PI/6;cyl(g,x+Math.cos(an)*1.5,4.95,7+Math.sin(an)*1.5,.13,.13,.28,M.yellow,10)}}
if(m.key==='rinser'){for(let k=-2;k<=2;k++){rod(g,[x+k*.95,4.7,5.1],[x+k*.95,3.2,5.1],.075,M.stainless);cyl(g,x+k*.95,3.05,5.1,.14,.14,.18,M.blue,12)}box(g,x,4.8,7,6.2,.25,5.2,M.stainless)}
if(m.key==='filler'){cyl(g,x,5.2,7,2.5,2.5,1.0,M.stainless,32);cyl(g,x,5.78,7,2.25,2.25,.16,M.blue,32);for(let k=-3;k<=3;k++){rod(g,[x+k*.72,4.95,7],[x+k*.72,2.1,7],.09,M.stainless);cyl(g,x+k*.72,2.0,7,.16,.16,.22,M.yellow,12)}}
if(m.key==='capper'){cyl(g,x,5.0,7,1.8,1.8,.5,M.yellow,24);cyl(g,x,5.35,7,.65,.65,.35,M.dark,20);for(let k=0;k<8;k++){const a=k*Math.PI/4;cyl(g,x+Math.cos(a)*1.3,4.55,7+Math.sin(a)*1.3,.22,.22,.65,M.stainless,12)}}
if(m.key==='labeler'){cyl(g,x-2,3.8,7,.65,.65,1.2,M.orange,20);cyl(g,x+2,3.8,7,.65,.65,1.2,M.orange,20);rod(g,[x-2,4.45,7],[x+2,4.45,7],.09,M.stainless);box(g,x,3.8,5.0,3.2,1.2,.22,M.white)}
if(m.key==='inspection'){for(let dx of [-2,2])box(g,x+dx,4.1,7,.32,3.1,.32,M.dark);box(g,x,5.65,7,4.6,.3,.5,M.red);for(let dx of [-1.5,1.5]){const l=cyl(g,x+dx,4.4,7,.16,.16,.22,M.green,12);l.rotation.x=Math.PI/2}}
if(m.key==='packer'){box(g,x,4.4,7,5.4,.4,5.2,M.white);for(let dx of [-1.8,0,1.8])rod(g,[x+dx,5.8,7],[x+dx,4.5,7],.11,M.orange);box(g,x,5.9,7,5.4,.25,5.2,M.steel)}
label(m.name,x,7.2,2.0,8.5);
});
// reject lane with red guarded collection bin
box(scene,72,.55,-1,9,1.1,3.2,M.red);box(scene,72,1.3,-1,8.2,.3,2.6,M.orange);label('REJECT BIN',72,4,-3,7);
// raw bottle storage racks and blue PET bottle crates
for(let r=0;r<3;r++){box(scene,4+r*3.2,1.1,18,2.6,2.1,3.2,M.wood);for(let a=0;a<3;a++)for(let b=0;b<3;b++)cyl(scene,3.4+r*3.2+a*.65,2.35,17.0+b*.7,.18,.18,.62,mat(0x8fd2e1,.2),12)}
for(let x of [18,23,28]){for(let y of [1.5,3.5,5.5])box(scene,x,y,19,4,.16,1.2,M.steel);for(let z of [18.35,19.65])box(scene,x,3.5,z,.12,4.5,.12,M.orange)}
label('EMPTY BOTTLE STORAGE',22,7,22,12);
// cartons, finished goods pallets, stretch wrap and dispatch staging
box(scene,93,.22,18,22,.45,12,mat(0x737c7c));
for(let px of [86,92,98,104]){box(scene,px,.55,17,4.6,.5,4.5,M.wood);for(let layer=0;layer<2;layer++)for(let a=0;a<2;a++)for(let b=0;b<2;b++)box(scene,px-1.05+a*2.1,1.15+layer*1.45,16.0+b*2.0,1.95,1.25,1.85,M.wood)}
for(let x of [87,97,107]){box(scene,x,4.2,-17,7,7,.35,M.dark);for(let y=1;y<7;y+=.65)box(scene,x,y,-16.78,6.5,.07,.08,M.stainless)}
// Dispatch signage and loading-bay details.
label('FINISHED GOODS & DISPATCH',96,8,23,16);
for(let x of [88,100,112]){box(scene,x,5.1,34.7,7.5,7.8,.42,M.dark);box(scene,x,5.1,34.42,6.7,7.0,.12,M.glass);for(let y=1.4;y<8;y+=.9)box(scene,x,y,34.28,6.7,.07,.08,M.stainless)}
// Yellow pedestrian crossing and dock safety bollards.
for(let x=82;x<=110;x+=2.2)box(scene,x,.075,30.4,1.05,.045,.22,M.yellow);
for(let x of [83,113])cyl(scene,x,.8,33.0,.18,.18,1.5,M.yellow,12);
// dispatch roller conveyor and loading dock ramp
box(scene,97,1.0,26,23,.45,2.8,M.belt);for(let x=87;x<108;x+=1.5)cyl(scene,x,.72,24.65,.2,.2,.3,M.steel,10);
box(scene,104,.12,34,15,.25,7,mat(0x6c7779));
// forklift model with wheels, mast, forks, beacon and carried pallet
const forklift=new THREE.Group();scene.add(forklift);box(forklift,0,1.0,0,3.7,1.25,2.1,M.yellow);box(forklift,-.3,2.0,0,1.7,1.2,1.7,M.glass);box(forklift,-.3,2.65,0,.18,.18,.18,M.orange);box(forklift,1.65,1.55,0,.2,2.8,.2,M.dark);box(forklift,1.95,.45,0,1.6,.16,2,M.stainless);
for(let wx of [-1.1,1.1])for(let wz of [-.9,.9]){const wh=cyl(forklift,wx,.45,wz,.48,.48,.34,M.black,16);wh.rotation.x=Math.PI/2}
box(forklift,2.65,.38,-.55,2.1,.12,.16,M.stainless);box(forklift,2.65,.38,.55,2.1,.12,.16,M.stainless);
const forkLoad=new THREE.Group();forklift.add(forkLoad);box(forkLoad,3.55,.68,0,2.2,.22,1.8,M.wood);for(let a=0;a<2;a++)for(let b=0;b<2;b++)box(forkLoad,3.55+(a-.5)*.95,1.45,(b-.5)*.8,.88,1.25,.72,mat(0xc59a62));
// bottle model: clear PET bottle, green beverage, neck and cap
const bottleGeo=new THREE.CylinderGeometry(.34,.39,1.35,18),bottleBody=new THREE.MeshStandardMaterial({color:0x9bd9eb,transparent:true,opacity:.62,roughness:.18,metalness:.05}),liquidMat=new THREE.MeshStandardMaterial({color:0x27a56e,transparent:true,opacity:.88,roughness:.2}),capMat=mat(0xe8c34a,.3,.1);
function makeBottle(){const g=new THREE.Group();const body=new THREE.Mesh(bottleGeo,bottleBody);body.position.y=.78;g.add(body);const fill=new THREE.Mesh(new THREE.CylinderGeometry(.29,.32,.68,16),liquidMat);fill.position.y=.48;g.add(fill);cyl(g,0,1.52,0,.17,.17,.2,bottleBody,16);cyl(g,0,1.68,0,.2,.2,.17,capMat,16);g.scale.setScalar(1.48);return g}
const bottleObjects=new Map();
// visibly different uniform colours and full PPE: technician blue/white, labourer green/orange
function personModel(role){const tech=role==='tech',shirt=tech?M.bluePPE:M.greenPPE,helmet=tech?M.white:M.orange,vest=tech?mat(0x50a9d5):mat(0xf0c43b),pants=mat(0x263440),g=new THREE.Group();cyl(g,0,1.35,0,.28,.23,.78,shirt);cyl(g,0,1.9,0,.2,.2,.16,M.skin);const head=new THREE.Mesh(new THREE.SphereGeometry(.21,16,12),M.skin);head.position.y=2.12;g.add(head);const hard=new THREE.Mesh(new THREE.SphereGeometry(.25,16,10,0,Math.PI*2,0,Math.PI/2),helmet);hard.position.y=2.24;g.add(hard);box(g,0,1.38,.22,.5,.56,.04,vest);const limbs=[];for(let s of [-1,1]){const arm=rod(g,[s*.22,1.65,0],[s*.35,1.05,0],.095,shirt);const leg=rod(g,[s*.12,1.0,0],[s*.15,.22,0],.12,pants);limbs.push(arm,leg)}const boots=box(g,0,.13,.08,.48,.2,.55,M.black);return {group:g,limbs,role,phase:Math.random()*6.28}}
const workerObjects=new Map(),techObjects=new Map();
function updatePeople(list,map,role){const seen=new Set();(list||[]).forEach(p=>{seen.add(p.id);if(!map.has(p.id)){const obj=personModel(role);map.set(p.id,obj);scene.add(obj.group)}const o=map.get(p.id);o.group.position.set(p.x,0,p.y);o.group.rotation.y=String(p.state||'').includes('WALK')?Math.PI/2:0;o.group.userData.state=p.state;o.group.scale.setScalar(1.58)});for(const [id,o] of map){if(!seen.has(id)){scene.remove(o.group);map.delete(id)}}}
// work lights, fire-safety equipment, emergency doors and floor signage
for(let x=5;x<110;x+=18){box(scene,x,3.0,-20.45,1.0,2.0,.15,M.red);box(scene,x,4.15,-20.35,.65,.25,.08,M.white)}
for(let z of [-9,2,14,26]){box(scene,112,2.5,z,.18,4.5,2.6,M.green);box(scene,111.85,4.8,z,.1,.3,1.8,M.white)}
// simulation frame and playback controls
let idx=0,playing=true,last=performance.now(),acc=0;const slider=document.getElementById('timeline'),speedControl=document.getElementById('speed');slider.max=Math.max(0,FRAMES.length-1);slider.value=0;
function setFrame(i){idx=Math.max(0,Math.min(FRAMES.length-1,i));const f=FRAMES[idx];const active=new Set();(f.bottles||[]).forEach(b=>{active.add(b.id);if(!bottleObjects.has(b.id)){const o=makeBottle();scene.add(o);bottleObjects.set(b.id,o)}const o=bottleObjects.get(b.id);o.position.set(b.x,b.z||.8,b.y)});for(const [id,o] of bottleObjects){if(!active.has(id)){scene.remove(o);bottleObjects.delete(id)}}
updatePeople(f.labourers,workerObjects,'labourer');updatePeople(f.technicians,techObjects,'tech');
MACHINES.forEach(m=>{const s=(f.statuses||{})[m.key]||'IDLE',lamp=machineGroups[m.key].userData.lamp;const c=s==='RUNNING'?0x22b879:s==='REPAIRING'?0xe34b43:s==='WAITING TECH'?0xa65bb5:s==='TECH EN ROUTE'?0xe6b93f:s==='BLOCKED'?0xe59a32:0x82929a;lamp.material=mat(c,.25);machineGroups[m.key].userData.status=s;});
const techs=f.technicians||[],busy=techs.filter(t=>t.state!=='AT MAINTENANCE BAY');document.getElementById('repairdetails').innerHTML=busy.length?busy.map(t=>{const m=MACHINES.find(v=>v.key===t.machine),name=m?m.name:(t.machine||'Maintenance');const remain=t.state==='REPAIRING'?Math.max(0,(t.repair_end||f.time)-f.time).toFixed(2)+' simulated min':'—';return `<b>Technician ${t.id}</b> · ${t.state}<br>Machine: ${name}<br>Repair remaining: <b>${remain}</b><br>Travel: ${(t.walking_time||0).toFixed(2)} min · Technician queue: ${(t.queue_wait||0).toFixed(2)} min`;}).join('<hr style="border-color:#52616b">'):'No active maintenance calls';
const packed=Math.floor((f.packed_count||0)/12);if(scene.userData.cases)scene.userData.cases.forEach(o=>scene.remove(o));scene.userData.cases=[];for(let n=0;n<Math.min(packed,24);n++){const o=box(scene,87+(n%4)*4.1,1.1+Math.floor(n/12)*1.4,16+Math.floor(n/4)%3*2.2,3.4,1.35,1.9,M.wood);scene.userData.cases.push(o)}
const phase=(f.time*.09)%1;forklift.position.set(86+phase*18,0,31);forklift.rotation.y=phase>.5?Math.PI:0;
document.getElementById('stats').innerHTML=`Factory time: <b>${f.time.toFixed(1)} simulated min</b><br>Created: ${f.created} &nbsp; · &nbsp; Good: ${f.completed}<br>Rejected: ${f.rejected} &nbsp; · &nbsp; Cases: ${f.case_count}<br>Active technicians: ${busy.length} &nbsp; · &nbsp; Labourers: ${(f.labourers||[]).length}`;
document.getElementById('clock').textContent=f.time.toFixed(1)+' simulated min';slider.value=idx;}
document.getElementById('play').onclick=()=>{playing=!playing;document.getElementById('play').textContent=playing?'PAUSE':'PLAY'};
document.getElementById('reset').onclick=()=>{playing=false;document.getElementById('play').textContent='PLAY';setFrame(0)};
slider.oninput=()=>{playing=false;document.getElementById('play').textContent='PLAY';setFrame(Number(slider.value))};
function setCamera(p,t){camera.position.set(...p);controls.target.set(...t);controls.update()}
const views=['viewAll','viewLine','viewMaint','viewDispatch'];function activate(id){views.forEach(v=>document.getElementById(v).classList.toggle('active',v===id));if(id==='viewAll')setCamera([62,43,112],[54,2.8,8]);if(id==='viewLine')setCamera([49,23,57],[49,2.5,7]);if(id==='viewMaint')setCamera([16,13,25],[9,2.5,0]);if(id==='viewDispatch')setCamera([96,18,45],[96,2.5,20])}views.forEach(id=>document.getElementById(id).onclick=()=>activate(id));
document.getElementById('roofToggle').onclick=()=>{const show=!roofFrame.visible;roofFrame.visible=show;roofPanels.visible=show;document.getElementById('roofToggle').textContent=show?'Hide roof':'Show roof'};
document.getElementById('fullScreen').onclick=()=>{const el=document.documentElement;if(!document.fullscreenElement){el.requestFullscreen?.()}else{document.exitFullscreen?.()}};
function animate(now){requestAnimationFrame(animate);const dt=Math.min(.1,(now-last)/1000);last=now;if(playing){acc+=dt*(1/.35)*Number(speedControl.value);if(acc>=1){const n=Math.floor(acc);acc-=n;setFrame(idx+n);if(idx>=FRAMES.length-1){playing=false;document.getElementById('play').textContent='PLAY'}}}const wt=now*.006;for(const o of [...workerObjects.values(),...techObjects.values()]){const walk=String(o.group.userData.state||'').includes('WALK');o.limbs.forEach((limb,i)=>{limb.rotation.x=walk?Math.sin(wt+o.phase+(i%2)*Math.PI)*.42:0})}controls.update();renderer.render(scene,camera)}
setFrame(0);requestAnimationFrame(animate);window.addEventListener('resize',()=>{camera.aspect=mount.clientWidth/mount.clientHeight;camera.updateProjectionMatrix();renderer.setSize(mount.clientWidth,mount.clientHeight)});
</script></body></html>"""
    html = html.replace("__FRAME_DATA__", frame_json).replace("__MACHINE_DATA__", machine_json)
    components.html(html, height=900, scrolling=False)


# ---------------------------------------------------------
# 4. RUN THE SIMULATION
# ---------------------------------------------------------

def run_factory(
    duration,
    buffer_capacity,
    technicians,
    mttf_multiplier,
    mttr_multiplier,
    source_interval,
    conveyor_time,
    reject_probability,
    seed,
):
    env = simpy.Environment()
    twin = BottlingDigitalTwin(
        env=env,
        buffer_capacity=buffer_capacity,
        technicians=technicians,
        mttf_multiplier=mttf_multiplier,
        mttr_multiplier=mttr_multiplier,
        source_interval=source_interval,
        conveyor_time=conveyor_time,
        reject_probability=reject_probability,
        seed=seed,
    )
    twin.start()
    env.run(until=duration)

    machine_rows = []
    for key in MACHINE_KEYS:
        m = twin.machine[key]
        machine_rows.append({
            "Machine": m["name"],
            "Failures": m["failure_count"],
            "Busy time (min)": round(m["busy_minutes"], 2),
            "Repair + technician delay (min)": round(m["repair_minutes"], 2),
            "Bottle queue time (min)": round(m["queue_minutes"], 2),
            "Final status": m["status"],
        })

    bottle_df = pd.DataFrame(twin.completed + twin.rejected)
    event_df = pd.DataFrame(twin.events)
    machine_df = pd.DataFrame(machine_rows)

    summary = {
        "Created": twin.total_created,
        "Completed": len(twin.completed),
        "Rejected": len(twin.rejected),
        "In system": max(0, twin.total_created - len(twin.completed) - len(twin.rejected)),
        "Cases sealed": twin.case_count,
        "Bottles packed": twin.packed_count,
        "Average lead time": (
            bottle_df.loc[bottle_df["Quality"] == "GOOD", "Lead time (min)"].mean()
            if not bottle_df.empty and (bottle_df["Quality"] == "GOOD").any() else 0
        ),
    }
    return twin, summary, bottle_df, event_df, machine_df


# ---------------------------------------------------------
# 5. STREAMLIT USER INTERFACE
# ---------------------------------------------------------

st.set_page_config(
    page_title="Beverage Bottling Factory - Final Edition",
    page_icon="B",
    layout="wide",
)

st.title("Beverage Bottling Plant Digital Twin")
st.caption("Open industrial factory simulation with bottle tracking, maintenance, packaging and dispatch")

with st.sidebar:
    st.header("Factory settings")
    duration = st.select_slider(
        "Simulation duration (factory minutes)",
        options=[15, 30, 60, 120, 240],
        value=60,
    )
    buffer_capacity = st.slider("Buffer capacity (bottles)", 2, 30, 12)
    technicians = st.slider("Available technicians", 1, 4, 2)
    source_interval = st.slider(
        "Bottle release interval (minutes)", 0.3, 1.5, 0.65, 0.05
    )
    conveyor_time = st.slider(
        "Travel time between machines (minutes)", 0.1, 1.0, 0.35, 0.05
    )
    mttf_multiplier = st.slider(
        "Machine reliability multiplier", 0.5, 2.0, 1.0, 0.1
    )
    mttr_multiplier = st.slider(
        "Repair duration multiplier", 0.5, 3.0, 1.0, 0.1
    )
    st.caption("Higher repair multiplier = longer simulated maintenance time.")
    reject_probability = st.slider(
        "Quality rejection probability (%)", 0.0, 5.0, 1.0, 0.5
    ) / 100
    seed = st.number_input("Random seed", min_value=1, max_value=99999, value=42)

    run_button = st.button("Run factory simulation", type="primary", use_container_width=True)

if run_button:
    with st.spinner("Running the discrete-event factory model..."):
        twin, summary, bottle_df, event_df, machine_df = run_factory(
            duration=duration,
            buffer_capacity=buffer_capacity,
            technicians=technicians,
            mttf_multiplier=mttf_multiplier,
            mttr_multiplier=mttr_multiplier,
            source_interval=source_interval,
            conveyor_time=conveyor_time,
            reject_probability=reject_probability,
            seed=int(seed),
        )
    st.session_state["real_twin_frames"] = twin.frames
    st.session_state["real_twin_summary"] = summary
    st.session_state["real_twin_bottles"] = bottle_df
    st.session_state["real_twin_events"] = event_df
    st.session_state["real_twin_machines"] = machine_df

if "real_twin_frames" not in st.session_state:
    st.info(
        "Set your factory parameters in the sidebar and click **Run factory simulation**. "
        "The model will create individual bottles and record their real simulated journey."
    )
    st.subheader("Production flow")
    st.write("Bottle infeed, unscrambling, rinsing, filling, capping, labelling, quality inspection, case packing and finished goods dispatch.")
else:
    frames = st.session_state["real_twin_frames"]
    summary = st.session_state["real_twin_summary"]
    bottle_df = st.session_state["real_twin_bottles"]
    event_df = st.session_state["real_twin_events"]
    machine_df = st.session_state["real_twin_machines"]

    st.subheader("Open 3D factory floor")
    st.markdown(
        "Explore the factory floor from the production line, maintenance workshop or dispatch area. The roof and overhead trusses are hidden initially so the people, bottles and machines remain unobstructed. The simulation clock and event history use simulated factory minutes."
    )
    render_browser_animation(frames)
    st.caption(
        "Technicians wear blue uniforms and white helmets. Labourers wear green uniforms and orange helmets. Machine status lights, repair activity and dispatch movement are replayed from the SimPy simulation. This is a simulated model, not live PLC or SCADA data."
    )

    with st.expander("Bottle-level production history and event log", expanded=False):
        st.subheader("Bottle-level production history")
        st.write(
            "Each completed or rejected bottle has its own start time, finish time, "
            "processing time, queue time, conveyor time and total lead time."
        )
        if bottle_df.empty:
            st.info("No bottles completed or rejected within this simulation window.")
        else:
            st.dataframe(bottle_df, use_container_width=True, hide_index=True)
            st.download_button(
                "Download bottle history CSV",
                bottle_df.to_csv(index=False).encode("utf-8"),
                "bottle_production_history.csv", "text/csv",
            )
        st.subheader("Timestamped factory event log")
        if event_df.empty:
            st.info("No events recorded.")
        else:
            st.dataframe(
                event_df.sort_values("Time (min)", ascending=False),
                use_container_width=True, hide_index=True, height=420,
            )
            st.download_button(
                "Download event log CSV",
                event_df.to_csv(index=False).encode("utf-8"),
                "factory_event_log.csv", "text/csv",
            )

    with st.expander("Machine performance and factory KPIs", expanded=False):
        st.dataframe(machine_df, use_container_width=True, hide_index=True)
        if not machine_df.empty:
            fig = go.Figure()
            fig.add_trace(go.Bar(x=machine_df["Machine"], y=machine_df["Busy time (min)"], name="Processing / busy time"))
            fig.add_trace(go.Bar(x=machine_df["Machine"], y=machine_df["Repair + technician delay (min)"], name="Repair + technician delay"))
            fig.update_layout(barmode="group", title="Machine time during the simulation", xaxis_title="Machine", yaxis_title="Minutes", height=420)
            st.plotly_chart(fig, use_container_width=True)
        packed = int(summary.get("Bottles packed", 0))
        good = int(summary.get("Completed", 0))
        awaiting_pack = max(0, good - packed)
        a, b, c, d, e = st.columns(5)
        a.metric("Bottles created", summary["Created"])
        b.metric("Good bottles", good)
        c.metric("Rejected", summary["Rejected"])
        d.metric("Good awaiting pack-out", awaiting_pack)
        e.metric("Cases dispatched", summary["Cases sealed"])
        st.caption(f"Production reconciliation: {packed} bottles packed + {awaiting_pack} good bottles awaiting pack-out = {good} good bottles.")
        st.metric("Average lead time", f"{summary['Average lead time']:.2f} min" if pd.notna(summary["Average lead time"]) else "—")

    with st.expander("Simulation assumptions and process details", expanded=False):
        st.markdown(
            """
            **Production flow:** Empty bottle storage → Unscrambler → Rinser → Filler → Capper → Labeler → Quality inspection → Case packer → Finished-goods staging → Dispatch.

            - Each bottle is a separate SimPy entity with its own timestamps.
            - Finite buffers create realistic waiting and blocking.
            - Machines process one bottle at a time and may fail according to an exponential time-to-failure assumption.
            - A technician can wait for a shared maintenance resource, walk to the failed machine, repair it and return to the maintenance bay.
            - Repair duration, technician queue delay and travel time are logged separately.
            - Labourers collect finished bottles and carry them to the dispatch staging area; 12 bottles form one simulated case.
            - Quality inspection can divert rejected bottles to a reject lane.
            """
        )
        st.warning(
            "This is a discrete-event simulation using illustrative assumptions, not live factory PLC/SCADA data. "
            "Validate cycle times, failure distributions, repair times, labour capacity and buffer sizes against plant data before interpreting outputs as real factory performance."
        )

st.divider()
st.caption(
    "Portfolio note: report assumptions clearly. This model measures simulated bottle "
    "lead time, processing time, queue time, conveyor time, breakdowns and maintenance delays."
)
