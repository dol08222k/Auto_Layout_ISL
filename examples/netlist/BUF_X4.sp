* BUF_X4 -- two-stage digital buffer (1.8 V), example input of the cell generator.
*   stage 1: P 1u / N 0.5u, stage 2 (x4): P 4u / N 2u, L 0.15u
.SUBCKT BUF_X4 in out VDD VSS
*.PININFO in:I out:O VDD:B VSS:B
MI1P n1 in VDD VDD pfet_01v8 W=1u L=0.15u M=1
MI1N n1 in VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MI2P out n1 VDD VDD pfet_01v8 W=4u L=0.15u M=1
MI2N out n1 VSS VSS nfet_01v8 W=2u L=0.15u M=1
.ENDS
