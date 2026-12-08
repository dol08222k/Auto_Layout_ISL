* INV2_HV -- two-stage 5 V inverter chain, example input of the cell generator (g5v0d10v5 only, one 5 V supply).
*   stage 1: P 2u / N 1u, stage 2: P 4u / N 2u, L 0.5u
.SUBCKT INV2_HV in out VH VSS
*.PININFO in:I out:O VH:B VSS:B
MP1 n1 in VH VH pfet_g5v0d10v5 W=2u L=0.5u M=1
MN1 n1 in VSS VSS nfet_g5v0d10v5 W=1u L=0.5u M=1
MP2 out n1 VH VH pfet_g5v0d10v5 W=4u L=0.5u M=1
MN2 out n1 VSS VSS nfet_g5v0d10v5 W=2u L=0.5u M=1
.ENDS
