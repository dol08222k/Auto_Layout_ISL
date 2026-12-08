* LS_HV_CORE -- 5 V level-shifter core (cross-coupled PMOS latch + output inverters), example input of the cell generator.
*   in / inb: complementary 1.8 V inputs (the 1.8 V input inverter is outside: one cell holds one supply class)
*   latch: N 2u / P 0.75u (L 1u), outputs: P 4u / N 2u, L 0.5u, all g5v0d10v5
.SUBCKT LS_HV_CORE in inb out outb VH VSS
*.PININFO in:I inb:I out:O outb:O VH:B VSS:B
MLN1 La in VSS VSS nfet_g5v0d10v5 W=2u L=0.5u M=1
MLN2 Lb inb VSS VSS nfet_g5v0d10v5 W=2u L=0.5u M=1
MLP1 La Lb VH VH pfet_g5v0d10v5 W=0.75u L=1u M=1
MLP2 Lb La VH VH pfet_g5v0d10v5 W=0.75u L=1u M=1
MLPO1 out La VH VH pfet_g5v0d10v5 W=4u L=0.5u M=1
MLNO1 out La VSS VSS nfet_g5v0d10v5 W=2u L=0.5u M=1
MLPO2 outb Lb VH VH pfet_g5v0d10v5 W=4u L=0.5u M=1
MLNO2 outb Lb VSS VSS nfet_g5v0d10v5 W=2u L=0.5u M=1
.ENDS
