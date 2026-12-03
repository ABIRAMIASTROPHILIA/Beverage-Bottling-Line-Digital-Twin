import simpy
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

SIM_TIME = 480
RANDOM_SEED = 42

class BottlingLineDigitalTwin:
    def __init__(self, env, rates, buffer_cap, mttf, mttr):
        self.env = env
        self.filler_time = 1.0 / rates['filler']
        self.capper_time = 1.0 / rates['capper']
        self.labeler_time = 1.0 / rates['labeler']
        self.palletizer_time = 1.0 / rates['palletizer']

        self.buf_fill_cap = simpy.Container(env, capacity=buffer_cap, init=0)
        self.buf_cap_lab = simpy.Container(env, capacity=buffer_cap, init=0)
        self.buf_lab_pal = simpy.Container(env, capacity=buffer_cap, init=0)

        self.mttf = mttf
        self.mttr = mttr

        self.completed_batches = 0
        self.starvation_time = {'capper': 0.0, 'labeler': 0.0, 'palletizer': 0.0}
        self.blockage_time = {'filler': 0.0, 'capper': 0.0, 'labeler': 0.0}
        self.downtime = {'filler': 0.0, 'capper': 0.0, 'labeler': 0.0, 'palletizer': 0.0}

    def run_machine_with_failures(self, name, proc_time):
        """Simulates processing a batch with stochastic micro-stoppages."""
        remaining = proc_time
        while remaining > 0:
            time_to_fail = np.random.exponential(self.mttf[name])
            if time_to_fail < remaining:
                yield self.env.timeout(time_to_fail)
                remaining -= time_to_fail
                repair = np.random.exponential(self.mttr[name])
                self.downtime[name] += repair
                yield self.env.timeout(repair)
            else:
                yield self.env.timeout(remaining)
                remaining = 0

    def filler(self):
        while True:
            yield self.env.process(self.run_machine_with_failures('filler', self.filler_time))
            t0 = self.env.now
            yield self.buf_fill_cap.put(1)
            self.blockage_time['filler'] += (self.env.now - t0)

    def capper(self):
        while True:
            t0 = self.env.now
            yield self.buf_fill_cap.get(1)
            self.starvation_time['capper'] += (self.env.now - t0)

            yield self.env.process(self.run_machine_with_failures('capper', self.capper_time))

            t1 = self.env.now
            yield self.buf_cap_lab.put(1)
            self.blockage_time['capper'] += (self.env.now - t1)

    def labeler(self):
        while True:
            t0 = self.env.now
            yield self.buf_cap_lab.get(1)
            self.starvation_time['labeler'] += (self.env.now - t0)

            yield self.env.process(self.run_machine_with_failures('labeler', self.labeler_time))

            t1 = self.env.now
            yield self.buf_lab_pal.put(1)
            self.blockage_time['labeler'] += (self.env.now - t1)

    def palletizer(self):
        while True:
            t0 = self.env.now
            yield self.buf_lab_pal.get(1)
            self.starvation_time['palletizer'] += (self.env.now - t0)

            yield self.env.process(self.run_machine_with_failures('palletizer', self.palletizer_time))
            self.completed_batches += 1


def simulate_scenario(rates, buffer_cap, mttf, mttr, n_runs=200):
    results = []
    for seed in range(n_runs):
        np.random.seed(RANDOM_SEED + seed)
        env = simpy.Environment()
        twin = BottlingLineDigitalTwin(env, rates, buffer_cap, mttf, mttr)

        env.process(twin.filler())
        env.process(twin.capper())
        env.process(twin.labeler())
        env.process(twin.palletizer())
        env.run(until=SIM_TIME)

        ideal_batches = SIM_TIME * min(rates.values())
        oee = (twin.completed_batches / ideal_batches) * 100

        results.append({
            'throughput_bottles': twin.completed_batches * 100,
            'oee_pct': oee,
            'filler_blockage': twin.blockage_time['filler'],
            'capper_blockage': twin.blockage_time['capper'],
            'labeler_downtime': twin.downtime['labeler']
        })
    return pd.DataFrame(results)


if __name__ == "__main__":
    nominal_rates = {'filler': 2.2, 'capper': 2.0, 'labeler': 1.8, 'palletizer': 2.1}
    base_mttf = {'filler': 45, 'capper': 40, 'labeler': 25, 'palletizer': 50}
    base_mttr = {'filler': 3.0, 'capper': 3.5, 'labeler': 5.0, 'palletizer': 2.5}

    df_base = simulate_scenario(nominal_rates, buffer_cap=5, mttf=base_mttf, mttr=base_mttr, n_runs=200)

    improved_mttf = {'filler': 45, 'capper': 40, 'labeler': 45, 'palletizer': 50}
    df_opt = simulate_scenario(nominal_rates, buffer_cap=20, mttf=improved_mttf, mttr=base_mttr, n_runs=200)

    base_mean = df_base['throughput_bottles'].mean()
    opt_mean = df_opt['throughput_bottles'].mean()
    gain_pct = ((opt_mean - base_mean) / base_mean) * 100

    print(f"Baseline Mean Shift Throughput: {base_mean:,.0f} bottles | OEE: {df_base['oee_pct'].mean():.2f}%")
    print(f"Optimized Mean Shift Throughput: {opt_mean:,.0f} bottles | OEE: {df_opt['oee_pct'].mean():.2f}%")
    print(f"Net Throughput Gain: +{gain_pct:.2f}% (+{opt_mean - base_mean:,.0f} bottles/shift)")

    plt.figure(figsize=(9, 5))
    plt.hist(df_base['throughput_bottles'], bins=20, alpha=0.65, label='Baseline (Buffer=5)', color='#d9534f')
    plt.hist(df_opt['throughput_bottles'], bins=20, alpha=0.65, label='Optimized (Buffer=20 + Labeler PM)', color='#2e7d32')
    plt.axvline(base_mean, color='#a94442', linestyle='--', linewidth=1.5)
    plt.axvline(opt_mean, color='#1b5e20', linestyle='--', linewidth=1.5)
    plt.title('Beverage Bottling Line Digital Twin: 200-Run Monte Carlo Shift Throughput', fontsize=12, fontweight='bold')
    plt.xlabel('Shift Output (Bottles per 8-Hour Shift)')
    plt.ylabel('Simulation Frequency')
    plt.legend()
    plt.grid(axis='y', alpha=0.3)
    plt.tight_layout()
    plt.savefig('digital_twin_throughput_comparison.png', dpi=300)
    print("Saved chart: digital_twin_throughput_comparison.png")
