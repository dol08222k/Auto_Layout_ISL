* OTA5T -- five-transistor OTA (1.8 V), example input of the cell generator.
*   matched automatically: input pair MN1 / MN2 (differential pair) and mirror load MP3 / MP4 (current mirror),
*   each split into 4 units of 4u -> A B B A A B B A, with a dummy unit at both row ends (*.DUMMY; dummies tied to the rail)
*   NMOS input pair inp / inn (16u / 1u), PMOS current-mirror load (16u / 1u), NMOS tail (16u / 1u) biased by vbn; single-ended out
.SUBCKT OTA5T inp inn vbn out VDD VSS
*.PININFO inp:I inn:I vbn:I out:O VDD:B VSS:B
*.DUMMY MN1 MN2 MDN1 MDN2
*.DUMMY MP3 MP4 MDP1 MDP2
MN1 x inp tail VSS nfet_01v8 W=16u L=1u M=1
MN2 out inn tail VSS nfet_01v8 W=16u L=1u M=1
MP3 x x VDD VDD pfet_01v8 W=16u L=1u M=1
MP4 out x VDD VDD pfet_01v8 W=16u L=1u M=1
MN5 tail vbn VSS VSS nfet_01v8 W=16u L=1u M=1
MDN1 VSS VSS VSS VSS nfet_01v8 W=4u L=1u M=1
MDN2 VSS VSS VSS VSS nfet_01v8 W=4u L=1u M=1
MDP1 VDD VDD VDD VDD pfet_01v8 W=4u L=1u M=1
MDP2 VDD VDD VDD VDD pfet_01v8 W=4u L=1u M=1
.ENDS
