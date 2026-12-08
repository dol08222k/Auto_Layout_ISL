* CMIRROR_1_4 -- current mirrors (1.8 V), example input of the cell generator: NMOS sink mirror 1:1 into a PMOS source
*   mirror 1:1:4.  iref: reference current in; out1 / out4: 1x / 4x source currents.  L 1u.
*   the mirror pairs MN0 / MN1 and MP0 / MP1 are matched automatically: 8 units of 4u each -> A B B A repeated 4 times
.SUBCKT CMIRROR_1_4 iref out1 out4 VDD VSS
*.PININFO iref:I out1:O out4:O VDD:B VSS:B
MN0 iref iref VSS VSS nfet_01v8 W=32u L=1u M=1
MN1 pb iref VSS VSS nfet_01v8 W=32u L=1u M=1
MP0 pb pb VDD VDD pfet_01v8 W=32u L=1u M=1
MP1 out1 pb VDD VDD pfet_01v8 W=32u L=1u M=1
MP4 out4 pb VDD VDD pfet_01v8 W=128u L=1u M=1
.ENDS
