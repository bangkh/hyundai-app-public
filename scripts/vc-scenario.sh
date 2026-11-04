#!/usr/bin/env bash
# Plays a carpool trip on the Pleos emulator through the Virtual Console HTTP API,
# so the app's vehicle events can be checked without clicking in the console.
#   adb forward tcp:8088 tcp:8088 && bash scripts/vc-scenario.sh
#   adb logcat -s SeatmateVehicle      # watch the events
# The console only accepts writes while a "browser" heartbeats, so this script heartbeats too.
set -u
V=${VC_URL:-http://127.0.0.1:8088}
STEP=${STEP_SECONDS:-3}

(while true; do curl -s -m 2 -X POST "$V/browser/session?client=vc-scenario" >/dev/null; sleep 1; done) &
HB=$!
trap 'kill $HB; curl -s -X POST "$V/browser/session?client=vc-scenario&closing=1" >/dev/null' EXIT
sleep 2

put() { echo "> $1  $(curl -s -m 5 -X PUT "$V/vehicle/$1" | head -c 80)"; sleep "$STEP"; }

put "seat?kind=occupied&area=passenger&value=false"   # start: driver alone
put "body?door_fr=true"                                # passenger door opens
put "body?door_fr=false"                               #   -> PASSENGER_DOOR_CYCLED
put "seat?kind=occupied&area=passenger&value=true"     #   -> PASSENGER_BOARDED
put "gear?gear=Drive"
put "controls?speed_kph=60"                            #   -> DRIVING_STARTED
put "turn-signal?mode=BlinkRight"                      #   -> QUIET_REQUIRED
put "turn-signal?mode=Off"                             #   -> QUIET_CLEARED
put "telltales/simulator?type=MasterWarning&state=On&color=Red"   # -> WARNING_ACTIVE
put "telltales/simulator?type=MasterWarning&state=Off&color=Red"  # -> WARNING_CLEARED
STEP=1 put "controls?speed_kph=62"
put "controls?speed_kph=25"                            #   -> HARD_BRAKE (37 km/h in 1 s)
for v in 20 15 10 5; do STEP=1 put "controls?speed_kph=$v"; done   # gentle slowdown, no HARD_BRAKE
put "controls?speed_kph=0"                             #   -> STOPPED
put "gear?gear=Park"                                   #   -> PARKED
put "body?door_fr=true"
put "seat?kind=occupied&area=passenger&value=false"    #   -> PASSENGER_LEFT
put "body?door_fr=false"                               #   -> PASSENGER_DOOR_CYCLED
