* DLATCH_TG -- transmission-gate D latch (1.8 V), example input of the cell generator: clock inverter, input TG
*   (open while clk high), two inverters, feedback TG (open while clk low).
.SUBCKT DLATCH_TG d clk q VDD VSS
*.PININFO d:I clk:I q:O VDD:B VSS:B
MPC clkb clk VDD VDD pfet_01v8 W=1u L=0.15u M=1
MNC clkb clk VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MPT1 x clkb d VDD pfet_01v8 W=1u L=0.15u M=1
MNT1 x clk d VSS nfet_01v8 W=0.5u L=0.15u M=1
MPI qb x VDD VDD pfet_01v8 W=1u L=0.15u M=1
MNI qb x VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MPO q qb VDD VDD pfet_01v8 W=2u L=0.15u M=1
MNO q qb VSS VSS nfet_01v8 W=1u L=0.15u M=1
MPT2 x clk q VDD pfet_01v8 W=1u L=0.15u M=1
MNT2 x clkb q VSS nfet_01v8 W=0.5u L=0.15u M=1
.ENDS
