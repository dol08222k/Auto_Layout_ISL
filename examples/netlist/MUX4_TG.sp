* MUX4_TG -- 4:1 transmission-gate multiplexer (1.8 V), example input of the cell generator.
*   y = a0 / a1 / a2 / a3 for {s1, s0} = 00 / 01 / 10 / 11.  Two-level TG tree: s0 picks a0|a1 -> m0 and a2|a3 -> m1, s1 picks m0|m1 -> y.
*   s0b / s1b from inverters in the cell (P 1u / N 0.5u).  TG: P 2u / N 1u, L 0.15u.  16 devices.
.SUBCKT MUX4_TG a0 a1 a2 a3 s0 s1 y VDD VSS
*.PININFO a0:I a1:I a2:I a3:I s0:I s1:I y:O VDD:B VSS:B
MI0P s0b s0 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MI0N s0b s0 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MI1P s1b s1 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MI1N s1b s1 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MT0P a0 s0 m0 VDD pfet_01v8 W=2u L=0.15u M=1
MT0N a0 s0b m0 VSS nfet_01v8 W=1u L=0.15u M=1
MT1P a1 s0b m0 VDD pfet_01v8 W=2u L=0.15u M=1
MT1N a1 s0 m0 VSS nfet_01v8 W=1u L=0.15u M=1
MT2P a2 s0 m1 VDD pfet_01v8 W=2u L=0.15u M=1
MT2N a2 s0b m1 VSS nfet_01v8 W=1u L=0.15u M=1
MT3P a3 s0b m1 VDD pfet_01v8 W=2u L=0.15u M=1
MT3N a3 s0 m1 VSS nfet_01v8 W=1u L=0.15u M=1
MT4P m0 s1 y VDD pfet_01v8 W=2u L=0.15u M=1
MT4N m0 s1b y VSS nfet_01v8 W=1u L=0.15u M=1
MT5P m1 s1b y VDD pfet_01v8 W=2u L=0.15u M=1
MT5N m1 s1 y VSS nfet_01v8 W=1u L=0.15u M=1
.ENDS
