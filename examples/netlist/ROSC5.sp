* ROSC5 -- 5-stage ring oscillator with enable (1.8 V), example input of the cell generator: NAND2 (en, feedback) + four
*   inverters = five inversions; out = the last stage, fed back to the NAND.  en low: out held high.
*   P 1u / N 0.5u (NAND NMOS 1u), L 0.15u
.SUBCKT ROSC5 en out VDD VSS
*.PININFO en:I out:O VDD:B VSS:B
MPA n1 en VDD VDD pfet_01v8 W=1u L=0.15u M=1
MPB n1 out VDD VDD pfet_01v8 W=1u L=0.15u M=1
MNA n1 en nx VSS nfet_01v8 W=1u L=0.15u M=1
MNB nx out VSS VSS nfet_01v8 W=1u L=0.15u M=1
MP2 n2 n1 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MN2 n2 n1 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MP3 n3 n2 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MN3 n3 n2 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MP4 n4 n3 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MN4 n4 n3 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
MP5 out n4 VDD VDD pfet_01v8 W=1u L=0.15u M=1
MN5 out n4 VSS VSS nfet_01v8 W=0.5u L=0.15u M=1
.ENDS
