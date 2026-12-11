Road Race NES port (repo C:\dev\AI\!ATARI_PORTS\road-race). LOW-TOKEN MODE.
Read HANDOFF.md only.

All tests are off: no host checks, no emulator runs. No advisor, no subagents unless clearly cheaper. No git writes.
Short answers. Build with .\build.ps1, give me a short playtest checklist and stop.

Next prepare attract mode. Do not debug or reverse engineer anythng.
Attract mode is muted as on atari. Car should accelerate blindly until 142 mph (gear shifting included).
Car should never reach side of the road and should keep safe distance from it. This is the only steering performed.
All collision physics should be on (so the car crashes into other cars all the time). 
"START" ENGINE message should be displayed.
