'use strict';
'require view';
'require rpc';
'require poll';

const getStatus = rpc.declare({ object: 'luci.wma301-hnat', method: 'status', expect: {} });
const unavailable = '无法读取';
const stateNames = { BIND: '已绑定', Unbind: '未绑定', FIN: '结束', Invalid: '无效' };

function flag(value) {
	return value === true ? '已启用' : value === false ? '已关闭' : unavailable;
}

function row(label, value) {
	return E('tr', { 'class': 'tr' }, [
		E('td', { 'class': 'td left' }, label),
		E('td', { 'class': 'td' }, document.createTextNode(String(value)))
	]);
}

function section(title, rows) {
	return E('div', { 'class': 'cbi-section' }, [
		E('h3', title), E('table', { 'class': 'table' }, rows)
	]);
}

function contents(data) {
	if (!data || !Object.prototype.hasOwnProperty.call(data, 'hook'))
		return [ E('p', { 'role': 'status' }, '读取驱动状态失败，等待下次刷新。') ];

	const ppe = data.ppe || [];
	const allBind = ppe.length && ppe.every(e => e.state === 'BIND');
	const flowRows = ppe.map(e => row('PPE ' + e.id + ' · ' + stateNames[e.state] + ' / 容量',
		e.count.toLocaleString() + ' / ' + e.size.toLocaleString()));
	const warpRows = (data.warp || []).map(e => row('WARP ' + e.id + ' 硬件发送', flag(e.hw_tx)));
	return [
		section('网络转发 · HNAT', [
			row('HNAT 转发钩子', flag(data.hook)),
			row('驱动设置的 WAN 接口', data.wan || unavailable),
			row('驱动绑定的 WAN 设备', data.wan_device === 'NULL' ? '未绑定' : data.wan_device || unavailable),
			row('已绑定硬件流表项', allBind ? ppe.reduce((n, e) => n + e.count, 0).toLocaleString()
				: ppe.length ? '当前统计口径未覆盖全部 BIND 表项' : unavailable)
		]),
		section('PPE 流表', flowRows.length ? flowRows : [row('驱动统计', unavailable)]),
		section('无线加速 · WARP', [
			row('HNAT 已登记无线接口', Array.isArray(data.wireless)
				? data.wireless.join('、') || '暂无登记' : unavailable),
			...(warpRows.length ? warpRows : [row('WARP 实例', data.warp ? '暂无实例' : unavailable)])
		])
	];
}

return view.extend({
	handleSave: null,
	handleSaveApply: null,
	handleReset: null,

	load: function() {
		return L.resolveDefault(getStatus(), null);
	},

	render: function(data) {
		const body = E('div', {}, contents(data));
		const refresh = () => {
			if (!body.isConnected) {
				poll.remove(refresh);
				return;
			}
			return L.resolveDefault(getStatus(), null).then(result => {
				body.replaceChildren(...contents(result));
			});
		};
		poll.add(refresh, 8);
		return E('div', {}, [ E('h2', 'MediaTek 硬件加速'), body ]);
	}
});
