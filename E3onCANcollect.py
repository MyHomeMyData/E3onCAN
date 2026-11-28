"""
   Copyright 2023 MyHomeMyData
   
   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
"""

import can          # https://pypi.org/project/python-can/
import argparse
import paho.mqtt.client as paho
import json
import datetime
import uuid

import Open3Edatapoints
import Open3EdatapointsVariants

import E3onCANdatapointsE380
import E3onCANdatapointsE3100CB

import Open3Ecodecs
import E3onCANcodecs

pgm_ver_str = 'V0.7.0 (2026-11-28)'

tsNextDecoding = {}

def mqttPublish(topic, payload, set_retain):
    ret = client_mqtt.publish(topic, payload, retain=set_retain)
    if ret.rc != paho.MQTT_ERR_SUCCESS:
        print(f"WARNING: MQTT publish to {topic} failed: {ret.rc}")
    return ret

def decodeData(device, canid, ts, did, databytes):
    def mqttdump(topic, obj, set_retain):
        if (type(obj)==dict):
            for k, itm in obj.items():
                mqttdump(topic+'/'+str(k),itm, set_retain)
        elif (type(obj)==list):
            for k in range(len(obj)):
                mqttdump(topic+'/'+str(k),obj[k], set_retain)
        else:
            mqttPublish(topic, str(obj), set_retain)

    didStr = str(did)
    didLen = len(databytes)
    tsNow = int(datetime.datetime.now().timestamp()*1000)
    if not didStr in tsNextDecoding:
        tsNextDecoding[didStr] = 0
    if tsGap == 0 or tsNow >= tsNextDecoding[didStr]:
        tsNextDecoding[didStr] = tsNow + tsGap
        key = f"{didStr}.{str(didLen)}"
        if (not key in dataIdentifiers) and (f"{didStr}.0" in dataIdentifiers) and (1 <= didLen <= Open3Edatapoints.dataIdentifiers["dids"][did].string_len):
            # no codec for this length: use variant with variable length (length 0), e.g. text plus terminating NUL.
            # The length of the general data point is the upper limit.
            key = f"{didStr}.0"
        if key in dataIdentifiers:
            try:
                topicPf = ''    # clear topic Prefix
                didNAME = dataIdentifiers[key].id
                values  = dataIdentifiers[key].decode(databytes)
            except Exception as e:
                # Exception while decoding
                topicPf = "$"   # set topic Prefix
                values = {
                            "Error": "Exception: "+str(e),
                            "Did": did,
                            "Raw": databytes.hex()
                        }
        else:
            # No codec available for this did
            topicPf = "$"   # set topic Prefix
            didNAME = "Unknown"
            values = {
                        "Error": "No codec found for did",
                        "Did": did,
                        "Raw": databytes.hex()
                    }

        if (args.mqtt != None):
            topicStr = topicPf + mqttformatstring.format(
                device = device,
                didName = didNAME,
                didNumber = did
            )
            set_retain = (retainall == True) or (did in retaindids)

            if (args.json == True):
                # Send one JSON message
                mqttPublish(f"{mqttParamas[2]}/{topicStr}", json.dumps(values), set_retain)
            else:
                # Split down to scalar types
                mqttdump(f"{mqttParamas[2]}/{topicStr}", values, set_retain)
            if (args.verbose == True):
                print(f"{did} {didNAME}: {json.dumps(values)}")
        else:
            if (args.verbose == True):
                if ts > 0:
                    dt_str = f"{datetime.datetime.fromtimestamp(ts)} "
                else:
                    dt_str = ''
                print(f"{dt_str}{did} {didNAME}: {json.dumps(values)}")
            else:
                print(f"{didNAME}: {json.dumps(values)}")

def evalMessages(bus, device, args):
    # frames of different CAN ids may interleave, so collect data per CAN id
    dataById = {}

    for msg in bus:
        id = msg.arbitration_id
        if not id in dataById:
            dataById[id] = {
                    "len"       : 0,
                    "timestamp" : 0,
                    "databytes" : bytearray(),
                    "did"       : 0,
                    "collecting": False,
                    "D0expected": 0x21,
            }
        data = dataById[id]
        if args.dev == 'e380':
            # e380 sends 8 bytes of data w/o any protocol
            # use CAN id as did
            did = id
            if (dids == None) or (str(did) in dids):
                decodeData(device,id,msg.timestamp,did,msg.data)
        elif args.dev == 'e3100cb' and len(msg.data) == 8:
            # e3100cb sends 8 bytes of data w/o any protocol
            # did = CAN id plus databyte 3
            did = f"{id}.{msg.data[3]:02d}"
            if (dids == None) or (did in dids):
                decodeData(device,id,msg.timestamp,did,msg.data[4:])    # Ignore bytes 0 to 3
        else:
            if data["collecting"]:
                if msg.data[0] == data["D0expected"]:
                    # append next part of data
                    data["databytes"] += msg.data[1:]
                    data["D0expected"] += 1
                    if data["D0expected"] > 0x2f:
                        data["D0expected"] = 0x20
                else:
                    # sequence broken, data is incomplete
                    data["collecting"] = False

            if not data["collecting"] and (msg.dlc > 4) and (msg.data[0] == 0x21) and (msg.data[3] in range(0xb0,0xc0)):
                data["did"] = msg.data[1]+256*msg.data[2]
                if data["did"] > 0 and data["did"] < 10000:
                    data["timestamp"] = msg.timestamp
                    D3 = msg.data[3]
                    if D3 in [0xb1,0xb2,0xb3,0xb4]:
                        # Single Frame B1,B2,B3,B4
                        data["len"] = D3-0xb0
                        data["databytes"] = msg.data[4:]
                        if ((dids == None) or (str(data["did"]) in dids)):
                            decodeData(device, id, data["timestamp"], data["did"],data["databytes"][0:data["len"]])

                    if D3 == 0xb0:
                        # Multi Frame B0
                        data["D0expected"] = msg.data[0]+1
                        if msg.data[4]==0xc1:
                            data["len"] = msg.data[5]
                            data["databytes"] = msg.data[6:]
                        else:
                            data["len"] = msg.data[4]
                            data["databytes"] = msg.data[5:]
                        data["collecting"] = True

                    if D3 in range(0xb5,0xc0):
                        # Multi Frame B5 .. BF
                        data["D0expected"] = msg.data[0]+1
                        data["len"] = D3-0xb0
                        data["databytes"] = msg.data[4:]
                        data["collecting"] = True

            # decode as soon as data is complete
            if data["collecting"] and (len(data["databytes"]) >= data["len"]):
                if ((dids == None) or (str(data["did"]) in dids)):
                    decodeData(device, id, data["timestamp"], data["did"],data["databytes"][0:data["len"]])
                data["collecting"] = False

def getFullDidsList(commonDids, variantDids={}):
    allDids = {}
    for did in commonDids:
        allDids[f"{str(did)}.{str(commonDids[did].string_len)}"] = commonDids[did]
        if did in variantDids:
            for didLen in variantDids[did]:
                allDids[f"{str(did)}.{str(didLen)}"] = variantDids[did][didLen]
    return allDids


help_version_string = f"{pgm_ver_str} using E3 data point definitions as of {Open3Edatapoints.dataIdentifiers['Version']} (common) and {Open3EdatapointsVariants.dataIdentifiers['Version']} (variants)"

parser = argparse.ArgumentParser(epilog=f'E3onCAN {help_version_string}')
parser.add_argument("-c", "--can", type=str, help="use can device, e.g. can0")
parser.add_argument("-f", "--file", type=str, help="use candump as input, e.g. candump_vx3")
parser.add_argument("-dev", "--dev", type=str, help="device type --dev vcal or --dev vx3 or --dev vair or --dev vdens or --dev e380 or --dev e3100cb")
parser.add_argument("-canid", "--canid", type=str, help="CAN id(s) to listen to, comma separated without spaces, e.g. --canid 0x451 or --canid 0x441,0x451, overrides CAN ids selected by device")
parser.add_argument("-r", "--read", type=str, help="read did, e.g. 0x173,0x174")
parser.add_argument("-raw", "--raw", action='store_true', help="return raw data for all dids")
parser.add_argument("-g", "--gap", type=str, help="minimum time gap (seconds) between decoding of specific dids. Default: immediate decoding.")
parser.add_argument("-m", "--mqtt", type=str, help="publish to server, e.g. 192.168.0.1:1883:topicname")
parser.add_argument("-mfstr", "--mqttformatstring", type=str, help="mqtt formatstring e.g. {didNumber}_{didName}")
parser.add_argument("-muser", "--mqttuser", type=str, help="mqtt username")
parser.add_argument("-mpass", "--mqttpass", type=str, help="mqtt password")
parser.add_argument("-j", "--json", action='store_true', help="send JSON structure")
parser.add_argument("-retain", "--retain", type=str, help="set retained flag for dids, e.g. 1834,1836")
parser.add_argument("-retainall", "--retainall", action='store_true', help="set retained flag for all dids")
parser.add_argument("-v", "--verbose", action='store_true', help="verbose info")
args = parser.parse_args()

Open3Ecodecs.flag_rawmode = args.raw
E3onCANcodecs.flag_rawmode = args.raw

if(args.dev != None):
    device = args.dev
else:
    device = 'vx3'
    print(f"No device specified. Using {device} as default.")

Open3Ecodecs.flag_dev = device

if not device in ['vx3','vair','vcal','vdens','e380','e3100cb']:
    print('Unknown device '+device+'. Aborting.')
    exit(0)

if (device in ['e380','e3100cb']) and (args.canid != None):
    print('Specification of CAN ids not allowed for energy meter. Aborting.')
    exit(0)

if device == 'e380':
    dataIdentifiers = getFullDidsList(E3onCANdatapointsE380.dataIdentifiersE380)
elif device == 'e3100cb':
    dataIdentifiers = getFullDidsList(E3onCANdatapointsE3100CB.dataIdentifiersE3100CB)
else:
    # load datapoints for common and variant did lists
    dataIdentifiers = getFullDidsList(Open3Edatapoints.dataIdentifiers["dids"], Open3EdatapointsVariants.dataIdentifiers["dids"])

devCANid = {
    "vcal" : list([0x693]),
    "vx3"  : list([0x441,0x451]),
    "vair" : list([0x451]),
    "vdens": list([0x451]),
    "e380" : list(E3onCANdatapointsE380.dataIdentifiersE380.keys()),
    "e3100cb" : list([0x569])
}

if (args.canid != None):
    try:
        if ' ' in args.canid:
            raise ValueError('spaces not allowed')
        CANid = list(dict.fromkeys(int(id, 0) for id in args.canid.split(",")))
    except:
        CANid = devCANid[device]
        print(f"WARNING: Could not evaluate given canid, using default value: {json.dumps(CANid)}")
else:
    CANid = devCANid[device]

if (args.read != None):
    dids_str=args.read.split(",")
    dids = []
    for did in dids_str:
        if (args.dev == 'e380') and (int(did, 0) in CANid):
            dids.append(str(int(did, 0)))
        elif args.dev == 'e3100cb':
            dids.append(did)
        else:
            dids.append(str(int(did, 0)))
else:
    dids = None

if (dids == []):
    print('No valid dids specified. Aborting.')
    exit(0)

if args.dev == 'e380':
    filters = []
    for id in CANid:
        if dids == None or str(id) in dids:
            filters.append({"can_id": id, "can_mask": 0x7FF, "extended": False})
else:
    filters = []
    for id in CANid:
        filters.append({"can_id": id, "can_mask": 0x7FF, "extended": False})

if(args.can != None):
    if args.file != None:
        print(f"WARNING: Both -c and -f specified. Using -c ({args.can}), ignoring -f.")
    channel = args.can
    args.file = None
elif (args.file != None):
    channel = args.file
else:
    channel = 'can0'

if args.gap != None:
    tsGap = int(float(args.gap) * 1000)
else:
    tsGap = 0

retainall = args.retainall
retaindids = []
if (args.retain != None):
    retaindids_str=args.retain.split(",")
    for did in retaindids_str:
        retaindids.append(int(did, 0))

client_mqtt = None
mqttParamas = None
mqttformatstring = "{didName}"
if(args.mqtt != None):
    mqttParamas = args.mqtt.split(":")
    if(args.mqttformatstring != None):
        mqttformatstring = args.mqttformatstring
    client_mqtt = paho.Client(paho.CallbackAPIVersion.VERSION2, f"E3onCANclient.py-{device}-{uuid.uuid4().hex[:8]}")
    if((args.mqttuser != None) and (args.mqttpass != None)):
        client_mqtt.username_pw_set(args.mqttuser , password=args.mqttpass)
    client_mqtt.connect(mqttParamas[0], int(mqttParamas[1]))
    client_mqtt.reconnect_delay_set(min_delay=1, max_delay=30)
    client_mqtt.loop_start()
    print("Wait for dids and publish to mqtt...")

try:
    if (args.file == None):
        with can.Bus(interface='socketcan',
                    channel=channel,
                    receive_own_messages=True, can_filters=filters) as bus:
            # iterate over received messages
            evalMessages(bus, device, args)
    else:
        import candump2msgbus as dump
        mydump = dump.candump2msgBus(args.file, CANid)
        evalMessages(mydump.file2messages(), device, args)

                                        
except (KeyboardInterrupt, InterruptedError):
    # got <STRG-C> or SIGINT (<kill -s SIGINT pid>)
    pass
