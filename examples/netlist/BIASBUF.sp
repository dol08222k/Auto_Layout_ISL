* BIASBUF -- unity-gain bias-voltage buffer (1.8 V), example input of the cell generator: 5-transistor OTA with its output
*   fed back to the inverting input (MN2 gate = out), tail current mirrored from ibias (diode MN6 -> tail MN5).
*   matched automatically: input pair MN1 / MN2, PMOS mirror load MP3 / MP4, tail mirror MN6 / MN5, 8 units of 4u each
*   -> A B B A repeated 4 times.  L 1u.
.SUBCKT BIASBUF vin ibias out VDD VSS
*.PININFO vin:I ibias:I out:O VDD:B VSS:B
MN1 x vin tail VSS nfet_01v8 W=32u L=1u M=1
MN2 out out tail VSS nfet_01v8 W=32u L=1u M=1
MP3 x x VDD VDD pfet_01v8 W=32u L=1u M=1
MP4 out x VDD VDD pfet_01v8 W=32u L=1u M=1
MN6 ibias ibias VSS VSS nfet_01v8 W=32u L=1u M=1
MN5 tail ibias VSS VSS nfet_01v8 W=32u L=1u M=1
.ENDS
