const STATE_LABEL = {
    TRIGGERED: "已触发", ASSIGNED: "已分派", ACKNOWLEDGED: "已签收", ARRIVED: "已到场",
    VERIFIED: "已核验", CLOSED: "已关闭", EXPIRED: "已过期", DISMISSED: "已驳回"
};
const ACTION_LABEL = {
    TRIGGER: "触发", ASSIGN: "分派", ACKNOWLEDGE: "签收", ARRIVE: "到场", VERIFY: "核验",
    CLOSE: "关闭", DISMISS: "驳回", EXPIRE: "过期", MERGED: "合并", REASSIGNED: "改派",
    OUTCOME: "处置结果"
};

function stateLabel(code) {
    return Object.prototype.hasOwnProperty.call(STATE_LABEL, code) ? STATE_LABEL[code] : code || "—";
}

function actionLabel(code) {
    return Object.prototype.hasOwnProperty.call(ACTION_LABEL, code) ? ACTION_LABEL[code] : code || "—";
}

function responseKpi(kpi) {
    const samples = Number(kpi.response_samples);
    const value = samples > 0
        ? '<b>' + Number(kpi.median_response_minutes).toFixed(1) + ' 分</b>' +
          '<span>（n=' + samples + ' 单，超时 ' + Number(kpi.overdue) + ' 单）</span>'
        : '<b>暂无签收记录</b>';
    return '<div class="kpi" title="响应时长为签收样本中位数。超时为当前逾期工单数。">' +
        '<span>平均响应</span>' + value + '</div>';
}
