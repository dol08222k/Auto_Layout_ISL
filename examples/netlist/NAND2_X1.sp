* NAND2_X1 -- 2-input NAND (1.8 V), example input of the cell generator: series NMOS stack, parallel PMOS.
.SUBCKT NAND2_X1 a b y VDD VSS
*.PININFO a:I b:I y:O VDD:B VSS:B
MPA y a VDD VDD pfet_01v8 W=1u L=0.15u M=1
MPB y b VDD VDD pfet_01v8 W=1u L=0.15u M=1
MNA y a n1 VSS nfet_01v8 W=1u L=0.15u M=1
MNB n1 b VSS VSS nfet_01v8 W=1u L=0.15u M=1
.ENDS
