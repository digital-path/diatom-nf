let currentDetail = null;
let currentCodeTab = 'request';
let formatted = true;

function monitorToken() {
  let token = sessionStorage.getItem('x3-monitor-token');
  if (!token) {
    token = window.prompt('Informe o token administrativo do monitoramento X3:') || '';
    if (token) sessionStorage.setItem('x3-monitor-token', token);
  }
  return token;
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;').replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function queryString() {
  const params = new URLSearchParams({ limit: '200' });
  const fields = {
    filterInvoice: 'invoice_number',
    filterOrder: 'order_number',
    filterOperation: 'operation',
    filterFrom: 'date_from',
    filterTo: 'date_to'
  };
  Object.entries(fields).forEach(([id, key]) => {
    const value = document.getElementById(id).value;
    if (value) params.set(key, value);
  });
  if (document.getElementById('filterErrors').checked) params.set('only_errors', 'true');
  return params.toString();
}

async function loadIntegrations() {
  const response = await fetch('/api/v1/x3-integrations?' + queryString());
  const data = await response.json();
  const body = document.getElementById('monitorBody');
  body.innerHTML = (data.data || []).map(item => {
    const successClass = item.success ? 'http-success' : 'http-error';
    return '<tr data-communication-id="' + escapeHtml(item.id) + '">' +
      '<td>' + new Date(item.occurred_at).toLocaleString('pt-BR') + '</td>' +
      '<td>' + escapeHtml(item.tracking_id || '—') + '</td>' +
      '<td>' + escapeHtml(item.order_number || '—') + '</td>' +
      '<td>' + escapeHtml(item.operation || '—') + '</td>' +
      '<td>' + escapeHtml(item.method) + '</td>' +
      '<td><span class="http-badge ' + successClass + '">' +
      escapeHtml(item.http_status || 'erro') + '</span></td>' +
      '<td>' + (item.duration_ms == null ? '—' : item.duration_ms + ' ms') + '</td>' +
      '<td>' + (item.success ? 'Sucesso' : 'Falha') + '</td></tr>';
  }).join('');
  document.getElementById('monitorCount').textContent =
    (data.total || 0) + ' comunicação(ões)';
  document.getElementById('monitorEmpty').classList.toggle('hidden', Boolean(data.data?.length));
  document.getElementById('monitorUpdated').textContent =
    'Atualizado às ' + new Date().toLocaleTimeString('pt-BR');
  body.querySelectorAll('tr[data-communication-id]').forEach(row => {
    row.addEventListener('click', () => openDetail(row.dataset.communicationId));
  });
}

async function openDetail(id) {
  const response = await fetch('/api/v1/x3-integrations/' + encodeURIComponent(id), {
    headers: { 'X-Monitor-Token': monitorToken() }
  });
  const data = await response.json();
  if (!response.ok) {
    alert(data.detail || 'Não foi possível abrir a comunicação.');
    return;
  }
  currentDetail = data;
  document.getElementById('detailTitle').textContent = data.operation || 'Comunicação X3';
  document.getElementById('detailMeta').innerHTML =
    '<span>HTTP ' + escapeHtml(data.http_status || 'sem resposta') + '</span>' +
    '<span>' + escapeHtml(data.method) + '</span>' +
    '<span>' + new Date(data.occurred_at).toLocaleString('pt-BR') + '</span>' +
    '<span>' + escapeHtml((data.duration_ms || 0) + ' ms') + '</span>' +
    '<span>Correlação: ' + escapeHtml(data.correlation_id) + '</span>';
  document.getElementById('downloadCode').dataset.communicationId = id;
  document.getElementById('detailBackdrop').classList.remove('hidden');
  document.getElementById('detailDrawer').classList.remove('hidden');
  renderCode();
}

function formatXml(value) {
  if (!value) return '(vazio)';
  try {
    const xml = new DOMParser().parseFromString(value, 'text/xml');
    const source = new XMLSerializer().serializeToString(xml);
    let depth = 0;
    return source.replace(/(>)(<)(\/*)/g, '$1\n$2$3').split('\n').map(line => {
      if (line.match(/^<\//)) depth = Math.max(0, depth - 1);
      const output = '  '.repeat(depth) + line;
      if (line.match(/^<[^!?/][^>]*[^/]>$/) && !line.match(/^<[^>]+\/>$/)) depth++;
      return output;
    }).join('\n');
  } catch (_) {
    return value;
  }
}

function currentCode() {
  if (!currentDetail) return '';
  const value = currentCodeTab === 'request'
    ? currentDetail.request_payload
    : currentDetail.response_payload || currentDetail.exception;
  return formatted ? formatXml(value) : (value || '(vazio)');
}

function renderCode() {
  document.getElementById('detailCode').textContent = currentCode();
  document.querySelectorAll('[data-code-tab]').forEach(button => {
    button.classList.toggle('active', button.dataset.codeTab === currentCodeTab);
  });
}

document.addEventListener('DOMContentLoaded', () => {
  loadIntegrations();
  document.getElementById('btnRefresh').addEventListener('click', loadIntegrations);
  document.getElementById('btnApplyFilters').addEventListener('click', loadIntegrations);
  document.getElementById('closeDetail').addEventListener('click', () => {
    document.getElementById('detailBackdrop').classList.add('hidden');
    document.getElementById('detailDrawer').classList.add('hidden');
  });
  document.querySelectorAll('[data-code-tab]').forEach(button => {
    button.addEventListener('click', () => {
      currentCodeTab = button.dataset.codeTab;
      renderCode();
    });
  });
  document.getElementById('toggleFormatted').addEventListener('click', () => {
    formatted = !formatted;
    renderCode();
  });
  document.getElementById('copyCode').addEventListener('click', async () => {
    await navigator.clipboard.writeText(currentCode());
  });
  document.getElementById('downloadCode').addEventListener('click', async event => {
    event.preventDefault();
    const id = event.currentTarget.dataset.communicationId;
    if (!id) return;
    const response = await fetch(
      '/api/v1/x3-integrations/' + encodeURIComponent(id) + '/download',
      { headers: { 'X-Monitor-Token': monitorToken() } }
    );
    if (!response.ok) {
      alert('Não foi possível baixar a comunicação.');
      return;
    }
    const blob = await response.blob();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'x3-' + id + '.xml';
    link.click();
    URL.revokeObjectURL(link.href);
  });
});
