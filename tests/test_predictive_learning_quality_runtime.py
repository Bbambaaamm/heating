"""Real HA engine, simulated devices: exclude contaminated learning windows."""
import asyncio
from copy import deepcopy
import unittest

from homeassistant.components.automation.config import PLATFORM_SCHEMA
from homeassistant.util import dt as dt_util
import test_heating_runtime as runtime


class LearningQualityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=runtime.HeatingRuntimeTests()
        await self.h.asyncSetUp()
        self.items={a['id']:a for a in runtime.read('automations.yaml')}
        self.a=deepcopy(self.items['predictive_heating_learning_cycle'])
        self.z='1p_kuchyn'
        self.temp='sensor.1_patro_kuchyn_aktualni_teplota'
        self.schedule='input_boolean.'+self.z+'_schedule_active'
        for e,s in {
            'input_boolean.predictive_heating_enable':'on',
            'input_boolean.predictive_heating_shadow_mode':'on',
            'input_boolean.heating_service_mode':'off',
            'input_select.heating_flow_state_v4':'NORMAL',
            'binary_sensor.heating_boiler_fault_clear':'on',
            'sensor.system_bus_status':'connected',
            'input_select.topeni_hydraulicka_podpurna_zona':'none',
            'binary_sensor.zona_'+self.z+'_okno_otevrene':'off',
            self.temp:'18',
            'weather.forecast_domov':'cloudy',
            'sensor.ems_esp_boiler_ph_boiler_burn_ratio_30m':'80',
            'sensor.ems_esp_boiler_ph_boiler_flow_mean_30m':'45',
            'sensor.ph_'+self.z+'_demand_mean_30m':'70',
        }.items():self.h.set(e,s)
        self.h.set('climate.'+self.z,'heat',temperature=21)
        for suffix,value in {'learned_rate':2,'bias_min':0,'last_error':9,'samples':4,'delivery_score':80,'mae':4,
                             'comfort_samples':0,'comfort_abs_error_mean':0,'comfort_abs_error_sum':0,'comfort_last_error':0}.items():
            self.h.set('input_number.ph_'+self.z+'_'+suffix,str(value))
        self.h.set('input_text.ph_'+self.z+'_status','shadow')
        # Keep actual HA wait/subscriptions, shorten timeout only; supply elapsed
        # half-hour to test rate normalization independently of test wall time.
        for s in self.a['action']:
            if 'wait_template' in s:s['timeout']={'milliseconds':100}
            if 'sample_started_at' in s.get('variables',{}):
                s['variables']['sample_started_at']='{{ as_timestamp(now()) - 1800 }}'

    async def asyncTearDown(self):
        await self.h.asyncTearDown()

    async def run_window(self,mutate=None):
        async def changes():
            await asyncio.sleep(.02)
            if mutate:mutate()
            else:self.h.set(self.temp,'19')
        task=asyncio.create_task(changes())
        await self.h.run_automation(self.a,{'trigger':{'entity_id':self.schedule}})
        await task

    def sample_count(self):
        return float(self.h.hass.states.get('input_number.ph_'+self.z+'_samples').state)

    async def test_clean_window_learns_and_writes_only_passive_helpers(self):
        PLATFORM_SCHEMA(deepcopy(self.a))
        await self.run_window()
        self.assertEqual(self.sample_count(),5)
        self.assertAlmostEqual(float(self.h.hass.states.get('input_number.ph_'+self.z+'_learned_rate').state),2,places=2)
        for d,s,data in self.h.calls:
            self.assertIn((d,s),{('input_number','set_value'),('logbook','log')})

    async def test_transient_fault_and_return_to_normal_is_rejected(self):
        def dirty():
            self.h.set('binary_sensor.heating_boiler_fault_clear','off')
            self.h.set('binary_sensor.heating_boiler_fault_clear','on')
        await self.run_window(dirty)
        self.assertEqual(self.sample_count(),4)
        self.assertFalse(any(d=='input_number' for d,_,_ in self.h.calls))

    async def test_changed_target_is_rejected(self):
        await self.run_window(lambda:self.h.set('climate.'+self.z,'heat',temperature=29))
        self.assertEqual(self.sample_count(),4)

    async def test_manual_or_recovery_or_sensor_loss_is_rejected(self):
        for entity,value in [('input_boolean.'+self.z+'_manual_override','on'),
                             ('input_select.heating_flow_state_v4','RESTORING'),
                             (self.temp,'unavailable')]:
            with self.subTest(entity=entity):
                old=self.h.hass.states.get(entity)
                await self.run_window(lambda:self.h.set(entity,value))
                self.assertEqual(self.sample_count(),4)
                self.h.set(entity,old.state,**dict(old.attributes))

    async def test_support_zone_is_not_a_room_heating_sample(self):
        self.h.set('input_select.topeni_hydraulicka_podpurna_zona','climate.'+self.z)
        await self.run_window()
        self.assertEqual(self.sample_count(),4)

    async def test_start_deficit_is_measured_separately_from_model_surrogate(self):
        evaluate=self.items['predictive_heating_shadow_evaluate']
        PLATFORM_SCHEMA(deepcopy(evaluate))
        await self.h.run_automation(evaluate,{'trigger':{'entity_id':self.schedule}})
        def value(s):return float(self.h.hass.states.get('input_number.ph_'+self.z+'_'+s).state)
        self.assertEqual(value('comfort_samples'),1)
        self.assertEqual(value('comfort_last_error'),-3)
        self.assertEqual(value('comfort_abs_error_mean'),3)
        self.assertEqual(value('last_error'),9)
        self.assertEqual(value('mae'),4)

    async def test_disabled_schedule_and_system_are_not_comfort_requests(self):
        a=self.items['predictive_heating_shadow_evaluate']
        for e in ['input_boolean.schedule_enable_'+self.z,'input_boolean.topny_system_enable']:
            self.h.set(e,'off')
            await self.h.run_automation(a,{'trigger':{'entity_id':self.schedule}})
            self.assertEqual(float(self.h.hass.states.get('input_number.ph_'+self.z+'_comfort_samples').state),0)
            self.h.set(e,'on')

    async def test_mean_accumulation_does_not_freeze_after_many_samples(self):
        self.h.set('input_number.ph_'+self.z+'_comfort_samples','200')
        self.h.set('input_number.ph_'+self.z+'_comfort_abs_error_sum','200')
        self.h.set('input_number.ph_'+self.z+'_comfort_abs_error_mean','1')
        self.h.set(self.temp,'19')
        for _ in range(200):
            await self.h.run_automation(self.items['predictive_heating_shadow_evaluate'],
                                        {'trigger':{'entity_id':self.schedule}})
        self.assertEqual(float(self.h.hass.states.get('input_number.ph_'+self.z+'_comfort_samples').state),400)
        self.assertEqual(float(self.h.hass.states.get('input_number.ph_'+self.z+'_comfort_abs_error_sum').state),600)
        self.assertEqual(float(self.h.hass.states.get('input_number.ph_'+self.z+'_comfort_abs_error_mean').state),1.5)

    async def test_surrogate_accuracy_cannot_grant_active_readiness(self):
        a=deepcopy(self.items['predictive_heating_readiness_eval'])
        a['variables']['zones']=[self.z]
        for s,v in [('mae',0),('last_error',0),('samples',100),('coast_samples',50),('confidence',0)]:
            self.h.set('input_number.ph_'+self.z+'_'+s,str(v))
        self.h.set('input_boolean.ph_'+self.z+'_ready_for_active','on')
        await self.h.run_automation(a)
        self.assertEqual(self.h.hass.states.get('input_boolean.ph_'+self.z+'_ready_for_active').state,'off')
