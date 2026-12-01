'use strict';
'require view';
'require uci';
'require rpc';
'require form';
'require fs';

const callLeds = rpc.declare({
	object: 'luci',
	method: 'getLEDs',
	expect: { '': {} }
});

function validateHHMM(section_id, value) {
	if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(String(value || '').trim()))
		return '请输入有效时间，格式为 HH:MM（00:00 - 23:59）';
	return true;
}

return view.extend({
	load() {
		return Promise.all([
			callLeds(),
			L.resolveDefault(fs.list('/www' + L.resource('view/system/led-trigger')), []),
			uci.load('system')
		]).then(function([leds, plugins]) {
			const tasks = [];
			for (let p of plugins) {
				const m = p.name.match(/^(.+)\.js$/);
				if (p.type != 'file' || m == null)
					continue;
				tasks.push(L.require('view.system.led-trigger.' + m[1]).then(L.bind(function(name) {
					return L.resolveDefault(L.require('view.system.led-trigger.' + name)).then(function(form) {
						return { name: name, form: form };
					});
				}, this, m[1])));
			}
			return Promise.all(tasks).then(function(loadedPlugins) {
				return [leds, loadedPlugins];
			});
		});
	},

	render([leds, plugins]) {
		let m, s, o;
		const triggers = [];
		for (let k in leds)
			for (let t of leds[k].triggers)
				triggers.push(t);

		if (!uci.get('system', 'led_schedule')) {
			uci.add('system', 'wma301_led', 'led_schedule');
			uci.set('system', 'led_schedule', 'night_enabled', '0');
			uci.set('system', 'led_schedule', 'night_start', '23:00');
			uci.set('system', 'led_schedule', 'night_end', '07:00');
		}
		if (!uci.get('system', 'wps')) {
			uci.add('system', 'wma301_button', 'wps');
			uci.set('system', 'wps', 'short_action', 'toggle_led');
			uci.set('system', 'wps', 'long_action', 'toggle_wifi');
			uci.set('system', 'wps', 'led_feedback', '1');
		}

		m = new form.Map('system', 'LED 与按键配置',
			'管理状态指示灯夜间免打扰、WPS 物理按键自定义动作，以及高级 LED 触发规则。');

		/* 1. Quick LED quiet toggle */
		s = m.section(form.TypedSection, 'system', '指示灯快捷控制');
		s.anonymous = true;
		s.addremove = false;
		o = s.option(form.Flag, 'leds_off', '强制关闭全部指示灯',
			'立即熄灭设备所有红/绿状态指示灯（兼容 WMA301 v2.0 / v2.1），优先级高于定时策略。');
		o.default = o.disabled;
		o.rmempty = false;

		/* 2. Scheduled night quiet window */
		s = m.section(form.NamedSection, 'led_schedule', 'wma301_led', '夜间定时免打扰',
			'在设定时段内自动关闭状态指示灯，次日自动恢复系统默认状态灯。');
		s.addremove = false;

		o = s.option(form.Flag, 'night_enabled', '启用夜间自动熄灯');
		o.default = o.disabled;
		o.rmempty = false;

		o = s.option(form.Value, 'night_start', '熄灯时间 (HH:MM)');
		o.default = '23:00';
		o.placeholder = '23:00';
		o.rmempty = false;
		o.validate = validateHHMM;
		o.depends('night_enabled', '1');

		o = s.option(form.Value, 'night_end', '恢复亮灯时间 (HH:MM)');
		o.default = '07:00';
		o.placeholder = '07:00';
		o.rmempty = false;
		o.validate = validateHHMM;
		o.depends('night_enabled', '1');

		/* 3. Physical WPS button (GPIO 0) customization */
		s = m.section(form.NamedSection, 'wps', 'wma301_button', 'WPS 物理按键自定义',
			'自定义 WMA301 机身正面闲置的 WPS 实体按键（GPIO 0）短按（< 3 秒）与长按（≥ 3 秒）动作；Reset 恢复出厂按键保持不变。');
		s.addremove = false;

		o = s.option(form.ListValue, 'short_action', '短按动作（< 3 秒）');
		o.value('none', '无动作');
		o.value('toggle_led', '一键切换状态指示灯（开 ↔ 关）');
		o.value('cycle_txpower', '切换 Wi-Fi 信号模式（穿墙 ↔ 均衡 ↔ 节能）');
		o.value('toggle_wifi', '一键开关 Wi-Fi 无线网络');
		o.default = 'toggle_led';
		o.rmempty = false;

		o = s.option(form.ListValue, 'long_action', '长按动作（≥ 3 秒）');
		o.value('none', '无动作');
		o.value('toggle_wifi', '一键开关 Wi-Fi 无线网络');
		o.value('toggle_led', '一键切换状态指示灯（开 ↔ 关）');
		o.value('cycle_txpower', '切换 Wi-Fi 信号模式（穿墙 ↔ 均衡 ↔ 节能）');
		o.value('reboot', '安全重启路由器');
		o.default = 'toggle_wifi';
		o.rmempty = false;

		o = s.option(form.Flag, 'led_feedback', '按键指示灯闪烁反馈',
			'按键触发切换后通过绿灯/红灯短闪提示执行状态（随后自动恢复当前的亮灯/熄灯策略）。');
		o.default = o.enabled;
		o.rmempty = false;

		/* 4. Original advanced sysfs LED triggers */
		s = m.section(form.GridSection, 'led', '高级 LED 触发规则');
		s.anonymous = true;
		s.addremove = true;
		s.sortable = true;
		s.addbtntitle = _('Add LED action');
		s.nodescriptions = true;

		s.option(form.Value, 'name', _('Name'));

		o = s.option(form.ListValue, 'sysfs', _('<abbr title="Light Emitting Diode">LED</abbr> Name'));
		Object.keys(leds).sort().forEach(function(name) {
			o.value(name);
		});

		o = s.option(form.ListValue, 'trigger', _('Trigger'));
		o.default = 'none';
		for (let plugin of plugins) {
			if (plugin.form.kernel == false) {
				o.value(plugin.name, plugin.form.trigger);
			} else if (triggers.indexOf(plugin.name) >= 0) {
				o.value(plugin.name, plugin.form.trigger);
			}
		}

		o.onchange = function(ev, section, value) {
			const nes = this.map.findElement('id', 'cbid.system.%s.trigger'.format(section)).nextElementSibling;
			for (let plugin of plugins) {
				if (plugin.name === value && nes)
					nes.innerText = plugin.form.description || '';
			}
		};

		o.load = function(section_id) {
			const trigger = uci.get('system', section_id, 'trigger');
			for (let plugin of plugins) {
				if (plugin.name === (trigger ?? this.default))
					this.description = plugin.form.description || ' ';
			}
			return trigger;
		};

		s.addModalOptions = function(s) {
			for (let plugin of plugins)
				plugin.form.addFormOptions(s);

			const opts = s.getOption();
			const removeIfNoneActive = function(original_remove_fn, section_id) {
				let isAnyActive = false;
				for (let optname in opts) {
					if (opts[optname].ucioption != this.ucioption)
						continue;
					if (!opts[optname].isActive(section_id))
						continue;
					isAnyActive = true;
					break;
				}
				if (!isAnyActive)
					original_remove_fn.call(this, section_id);
			};

			for (let optname in opts) {
				if (!opts[optname].ucioption || optname == opts[optname].ucioption)
					continue;
				opts[optname].remove = removeIfNoneActive.bind(opts[optname], opts[optname].remove);
			}
		};

		return m.render();
	}
});
