* CSINV -- current-starved inverter (1.8 V), example input of the cell generator: PMOS current source (gate vbp) above the
*   PMOS switch, NMOS switch above the NMOS current source (gate vbn); the bias voltages set the delay.
*   current sources: P 2u / N 1u, L 0.5u; switches: P 1u / N 0.5u, L 0.15u
.SUBCKT CSINV in vbp vbn out VDD VSS
*.PININFO in:I vbp:I vbn:I out:O VDD:B VSS:B
MPS sp vbp VDD VDD pfet_01v8 W=2u L=0.5u M=1
MPI out in sp VDD pfet_01v8 W=1u L=0.15u M=1
MNI out in sn VSS nfet_01v8 W=0.5u L=0.15u M=1
MNS sn vbn VSS VSS nfet_01v8 W=1u L=0.5u M=1
.ENDS
