* SALATCH -- StrongARM comparator latch (1.8 V), example input of the cell generator: input pair + clocked tail,
*   cross-coupled NMOS / PMOS, four clocked PMOS reset switches (clk low: outputs and internal nodes reset high).
.SUBCKT SALATCH clk inp inn outp outn VDD VSS
*.PININFO clk:I inp:I inn:I outp:O outn:O VDD:B VSS:B
MT tail clk VSS VSS nfet_01v8 W=2u L=0.15u M=1
MI1 dip inp tail VSS nfet_01v8 W=2u L=0.15u M=1
MI2 din inn tail VSS nfet_01v8 W=2u L=0.15u M=1
MN1 outn outp dip VSS nfet_01v8 W=1u L=0.15u M=1
MN2 outp outn din VSS nfet_01v8 W=1u L=0.15u M=1
MP1 outn outp VDD VDD pfet_01v8 W=1u L=0.15u M=1
MP2 outp outn VDD VDD pfet_01v8 W=1u L=0.15u M=1
MR1 outn clk VDD VDD pfet_01v8 W=1u L=0.15u M=1
MR2 outp clk VDD VDD pfet_01v8 W=1u L=0.15u M=1
MR3 dip clk VDD VDD pfet_01v8 W=1u L=0.15u M=1
MR4 din clk VDD VDD pfet_01v8 W=1u L=0.15u M=1
.ENDS
