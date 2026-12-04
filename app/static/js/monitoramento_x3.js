let currentDetail = null;
let currentCodeTab = 'request';
let formatted = true;
let currentPage = 1;
let pageSize = 10;
let totalPages = 1;

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;').replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function queryString() {
  const params = new URLSearchParams({
    limit: String(pageSize),
    offset: String((currentPage - 1) * pageSize)
  });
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
  const errorBox = document.getElementById('monitorError');
  errorBox.classList.add('hidden');
  const response = await AdminToken.fetch('/api/v1/x3-integrations?' + queryString());
  if (!response) return;
  const data = await response.json();
  if (!response.ok) {
    errorBox.textContent = response.status === 503
      ? 'O acesso administrativo não está configurado no servidor.'
      : data.detail || 'Não foi possível carregar o monitoramento.';
    errorBox.classList.remove('hidden');
    return;
  }
  const body = document.getElementById('monitorBody');
  body.innerHTML = (data.data || []).map(item => {
    const successClass = item.functional_success ? 'http-success' : 'http-error';
    const httpClass = item.http_success ? 'http-success' : 'http-error';
    const operationLabel = item.operation_label || 'Operação X3';
    const operationCode = item.operation_code || item.operation || '—';
    return '<tr data-communication-id="' + escapeHtml(item.id) + '">' +
      '<td>' + new Date(item.occurred_at).toLocaleString('pt-BR') + '</td>' +
      '<td>' + escapeHtml(item.tracking_id || '—') + '</td>' +
      '<td>' + escapeHtml(item.order_number || '—') + '</td>' +
      '<td><div class="operation-cell"><strong>' + escapeHtml(operationLabel) +
      '</strong><code>' + escapeHtml(operationCode) + '</code>' +
      '<small>' + escapeHtml(item.stage || 'Etapa não identificada') + '</small>' +
      (item.origin_event ? '<small>Origem: ' + escapeHtml(item.origin_event) + '</small>' : '') +
      '</div></td>' +
      '<td>' + escapeHtml(item.method) + '</td>' +
      '<td><span class="http-badge ' + httpClass + '">' +
      escapeHtml(item.http_status || 'erro') + '</span></td>' +
      '<td>' + (item.duration_ms == null ? '—' : item.duration_ms + ' ms') + '</td>' +
      '<td><span class="http-badge ' + successClass + '">' +
      (item.functional_success ? 'Sucesso funcional' : 'Falha funcional') +
      '</span>' + (!item.http_success && item.functional_success ? '' : '') +
      '</td></tr>';
  }).join('');
  document.getElementById('monitorCount').textContent =
    (data.total || 0) + ' comunicação(ões)';
  totalPages = Math.max(1, data.total_pages || 1);
  document.getElementById('pageInfo').textContent =
    'Página ' + (data.page || currentPage) + ' de ' + totalPages;
  document.getElementById('previousPage').disabled = currentPage <= 1;
  document.getElementById('nextPage').disabled = currentPage >= totalPages;
  document.getElementById('monitorEmpty').classList.toggle('hidden', Boolean(data.data?.length));
  document.getElementById('monitorUpdated').textContent =
    'Atualizado às ' + new Date().toLocaleTimeString('pt-BR');
  body.querySelectorAll('tr[data-communication-id]').forEach(row => {
    row.addEventListener('click', () => openDetail(row.dataset.communicationId));
  });
}

async function openDetail(id) {
  const response = await AdminToken.fetch(
    '/api/v1/x3-integrations/' + encodeURIComponent(id)
  );
  if (!response) return;
  const data = await response.json();
  if (!response.ok) {
    const errorBox = document.getElementById('monitorError');
    errorBox.textContent = data.detail || 'Não foi possível abrir a comunicação.';
    errorBox.classList.remove('hidden');
    return;
  }
  currentDetail = data;
  document.getElementById('detailTitle').textContent =
    data.operation_label || data.operation_code || 'Comunicação X3';
  document.getElementById('detailMeta').innerHTML =
    '<span>HTTP ' + escapeHtml(data.http_status || 'sem resposta') + '</span>' +
    '<span>' + (data.functional_success ? 'Sucesso funcional' : 'Falha funcional') + '</span>' +
    '<span>Código: ' + escapeHtml(data.operation_code || '—') + '</span>' +
    '<span>Etapa: ' + escapeHtml(data.stage || '—') + '</span>' +
    '<span>' + escapeHtml(data.method) + '</span>' +
    '<span>' + new Date(data.occurred_at).toLocaleString('pt-BR') + '</span>' +
    '<span>' + escapeHtml((data.duration_ms || 0) + ' ms') + '</span>' +
    '<span>Correlação: ' + escapeHtml(data.correlation_id) + '</span>';
  document.querySelector('[data-code-tab="request"]').textContent =
    'Requisição (' + String(data.request_format || 'texto').toUpperCase() + ')';
  document.querySelector('[data-code-tab="response"]').textContent =
    'Resposta (' + String(data.response_format || 'texto').toUpperCase() + ')';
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

function formatJson(value) {
  if (!value) return '(vazio)';
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch (_) {
    return value;
  }
}

function currentCode() {
  if (!currentDetail) return '';
  const value = currentCodeTab === 'request'
    ? currentDetail.request_payload
    : currentDetail.response_payload || currentDetail.exception;
  if (!formatted) return value || '(vazio)';
  const format = currentCodeTab === 'request'
    ? currentDetail.request_format
    : currentDetail.response_format;
  if (format === 'xml') return formatXml(value);
  if (format === 'json') return formatJson(value);
  return value || '(vazio)';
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
  document.getElementById('btnManageToken').addEventListener('click', async () => {
    await AdminToken.manage();
    loadIntegrations();
  });
  document.getElementById('btnApplyFilters').addEventListener('click', () => {
    currentPage = 1;
    loadIntegrations();
  });
  document.getElementById('pageSize').addEventListener('change', event => {
    pageSize = Number(event.target.value);
    currentPage = 1;
    loadIntegrations();
  });
  document.getElementById('previousPage').addEventListener('click', () => {
    if (currentPage <= 1) return;
    currentPage -= 1;
    loadIntegrations();
  });
  document.getElementById('nextPage').addEventListener('click', () => {
    if (currentPage >= totalPages) return;
    currentPage += 1;
    loadIntegrations();
  });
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
    document.getElementById('toggleFormatted').textContent = formatted
      ? 'Visualização original'
      : 'Visualização formatada';
    renderCode();
  });
  document.getElementById('copyCode').addEventListener('click', async () => {
    await navigator.clipboard.writeText(currentCode());
  });
  document.getElementById('downloadCode').addEventListener('click', async event => {
    event.preventDefault();
    const id = event.currentTarget.dataset.communicationId;
    if (!id) return;
    const response = await AdminToken.fetch(
      '/api/v1/x3-integrations/' + encodeURIComponent(id) +
        '/download?kind=' + encodeURIComponent(currentCodeTab)
    );
    if (!response) return;
    if (!response.ok) {
      const errorBox = document.getElementById('monitorError');
      errorBox.textContent = 'Não foi possível baixar a comunicação.';
      errorBox.classList.remove('hidden');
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
