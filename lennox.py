#!/usr/bin/env python3
import asyncio
import udi_interface
from lennoxs30api import s30api_async

LOGGER = udi_interface.LOGGER

MODE_TO_INT = {'off': 0, 'heat': 1, 'cool': 2, 'heat and cool': 3, 'emergency heat': 4}
INT_TO_MODE = {v: k for k, v in MODE_TO_INT.items()}
FAN_TO_INT = {'auto': 0, 'on': 1, 'circulate': 2}
INT_TO_FAN = {v: k for k, v in FAN_TO_INT.items()}
STATE_TO_INT = {'off': 0, 'idle': 0, 'heating': 1, 'cooling': 2}

class LennoxZone(udi_interface.Node):
    id = 'lennox_zone'
    drivers = [
        {'driver': 'ST', 'value': 0, 'uom': 17},
        {'driver': 'CLIHUM', 'value': 0, 'uom': 22},
        {'driver': 'CLISPH', 'value': 0, 'uom': 17},
        {'driver': 'CLISPC', 'value': 0, 'uom': 17},
        {'driver': 'CLIMD', 'value': 0, 'uom': 25},
        {'driver': 'CLIFS', 'value': 0, 'uom': 25},
        {'driver': 'CLIHCS', 'value': 0, 'uom': 25},
    ]

    def __init__(self, polyglot, primary, address, name, zone_id, controller):
        super().__init__(polyglot, primary, address, name)
        self.zone_id = zone_id
        self.controller = controller

    def cmd_query(self, command):
        self.controller.poll('shortPoll')

    def cmd_set_hsp(self, command):
        self.controller.set_zone_setpoint(self.zone_id, hsp=int(float(command.get('value', 68))))

    def cmd_set_csp(self, command):
        self.controller.set_zone_setpoint(self.zone_id, csp=int(float(command.get('value', 75))))

    def cmd_set_mode(self, command):
        mode_str = INT_TO_MODE.get(int(command.get('value', 0)))
        if mode_str:
            self.controller.set_zone_mode(self.zone_id, mode_str)

    def cmd_set_fan(self, command):
        fan_str = INT_TO_FAN.get(int(command.get('value', 0)))
        if fan_str:
            self.controller.set_zone_fan(self.zone_id, fan_str)

    commands = {
        'QUERY': cmd_query, 'SET_HSP': cmd_set_hsp, 'SET_CSP': cmd_set_csp,
        'SET_MODE': cmd_set_mode, 'SET_FAN': cmd_set_fan,
    }

class LennoxController(udi_interface.Node):
    id = 'lennox_ctrl'
    drivers = [{'driver': 'ST', 'value': 0, 'uom': 2}, {'driver': 'GV0', 'value': 0, 'uom': 17}]

    def __init__(self, polyglot, primary, address, name):
        super().__init__(polyglot, primary, address, name)
        self.poly = polyglot
        self.ip = None
        self.loop = asyncio.new_event_loop()
        self.discovered_zones = set()
        self.poly.subscribe(self.poly.START, self.start, address)
        self.poly.subscribe(self.poly.CUSTOMPARAMS, self.parameter_handler)
        self.poly.subscribe(self.poly.POLL, self.poll)
        self.poly.ready()
        self.poly.addNode(self)

    def parameter_handler(self, params):
        params = params or {}
        defaults = {
            'thermostat_ip': '',
        }
        missing = {k: v for k, v in defaults.items() if k not in params}
        if missing:
            custom_params = udi_interface.Custom(self.poly, 'customparams')
            custom_params.load(params)
            for k, v in missing.items():
                custom_params[k] = v
        self.ip = (params.get('thermostat_ip') or '').strip() or None
        LOGGER.info(f"Configured Lennox thermostat IP: {self.ip}")

    def start(self):
        LOGGER.info("Lennox S30/E30 plugin started.")
        self.poly.updateProfile()
        if self.ip:
            self.poll('shortPoll')

    async def _fetch_status(self):
        api = s30api_async(username=None, password=None, app_id=None, ip_address=self.ip)
        try:
            await api.serverConnect()
            systems = getattr(api, 'system_list', [])
            if not systems:
                return None
            for sys_obj in systems:
                await api.subscribe(sys_obj)
            for _ in range(20):
                await api.messagePump()
                if any(s.name and s.outdoorTemperature is not None for s in systems):
                    break
                await asyncio.sleep(0.5)
            sys_obj = systems[0]
            zones = []
            for z in getattr(sys_obj, 'zone_list', []):
                if z.temperature is not None:
                    zones.append({
                        'id': z.id, 'name': z.name or f'Zone {z.id + 1}',
                        'temp': z.temperature, 'humidity': z.humidity or 0,
                        'hsp': z.hsp or 0, 'csp': z.csp or 0,
                        'mode': str(z.systemMode or 'off').lower(),
                        'fan': str(z.fanMode or 'auto').lower(),
                        'state': str(z.tempOperation or 'off').lower(),
                    })
            return {'name': sys_obj.name, 'outdoor_temp': sys_obj.outdoorTemperature, 'zones': zones}
        finally:
            await api.shutdown()

    async def _run_zone_cmd(self, zone_id, action, value=None):
        api = s30api_async(username=None, password=None, app_id=None, ip_address=self.ip)
        try:
            await api.serverConnect()
            systems = getattr(api, 'system_list', [])
            if not systems:
                return
            sys_obj = systems[0]
            await api.subscribe(sys_obj)
            for _ in range(15):
                await api.messagePump()
                if any(z.temperature is not None for z in getattr(sys_obj, 'zone_list', [])):
                    break
                await asyncio.sleep(0.5)
            zone = sys_obj.getZone(zone_id)
            if not zone:
                return
            if action == 'hsp':
                await zone.perform_setpoint(r_hsp=value)
            elif action == 'csp':
                await zone.perform_setpoint(r_csp=value)
            elif action == 'mode':
                await zone.setHVACMode(value)
            elif action == 'fan':
                await zone.setFanMode(value)
            for _ in range(2):
                await api.messagePump()
                await asyncio.sleep(0.5)
        finally:
            await api.shutdown()

    def set_zone_setpoint(self, zone_id, hsp=None, csp=None):
        if not self.ip:
            return
        try:
            if hsp is not None:
                self.loop.run_until_complete(self._run_zone_cmd(zone_id, 'hsp', hsp))
            if csp is not None:
                self.loop.run_until_complete(self._run_zone_cmd(zone_id, 'csp', csp))
            self.poll('shortPoll')
        except Exception as e:
            LOGGER.error(f"Failed to set setpoint: {e}")

    def set_zone_mode(self, zone_id, mode_str):
        if not self.ip:
            return
        try:
            self.loop.run_until_complete(self._run_zone_cmd(zone_id, 'mode', mode_str))
            self.poll('shortPoll')
        except Exception as e:
            LOGGER.error(f"Failed to set HVAC mode: {e}")

    def set_zone_fan(self, zone_id, fan_str):
        if not self.ip:
            return
        try:
            self.loop.run_until_complete(self._run_zone_cmd(zone_id, 'fan', fan_str))
            self.poll('shortPoll')
        except Exception as e:
            LOGGER.error(f"Failed to set fan mode: {e}")

    def cmd_query(self, command):
        self.poll('shortPoll')

    def poll(self, pollflag):
        if pollflag == 'shortPoll' and self.ip:
            try:
                data = self.loop.run_until_complete(self._fetch_status())
                if not data:
                    self.setDriver('ST', 0)
                    return
                self.setDriver('ST', 1)
                if data['outdoor_temp'] is not None:
                    self.setDriver('GV0', int(round(data['outdoor_temp'])))
                for z in data['zones']:
                    addr = f"lzone_{z['id']}"
                    if addr not in self.discovered_zones:
                        self.poly.addNode(LennoxZone(self.poly, self.address, addr, z['name'], z['id'], self))
                        self.discovered_zones.add(addr)
                    node = self.poly.getNode(addr)
                    if node:
                        node.setDriver('ST', int(round(z['temp'])))
                        node.setDriver('CLIHUM', int(round(z['humidity'])))
                        node.setDriver('CLISPH', int(round(z['hsp'])))
                        node.setDriver('CLISPC', int(round(z['csp'])))
                        node.setDriver('CLIMD', MODE_TO_INT.get(z['mode'], 0))
                        node.setDriver('CLIFS', FAN_TO_INT.get(z['fan'], 0))
                        node.setDriver('CLIHCS', STATE_TO_INT.get(z['state'], 0))
            except Exception as e:
                LOGGER.error(f"Error polling Lennox thermostat: {e}")
                self.setDriver('ST', 0)

    commands = {'QUERY': cmd_query}

if __name__ == "__main__":
    try:
        polyglot = udi_interface.Interface([])
        polyglot.start('1.0.0')
        LennoxController(polyglot, 'controller', 'controller', 'Lennox Controller')
        polyglot.runForever()
    except (KeyboardInterrupt, SystemExit):
        pass
