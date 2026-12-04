// ==========================================
// VALIDAÇÃO XML x ERP - PRODUÇÃO
// ==========================================

// Estado da aplicação
var currentValidationData = null;
var currentAction = null;
var currentXmlId = null;
var pendingManualOrder = null;
var pendingAdminFlowAction = null;
var xmlEditPendingPayload = null;
var xmlEditOriginal = null;
var currentYitfCorrectionItem = null;
var manualLinkInFlight = false;
var orderItemsCache = {};
var orderDetailsState = {};
var manualAssociationState = {};
var orderSelectionState = {
  page: 1,
  pageSize: 25,
  cursors: [null],
  nextCursor: null,
  hasMore: false,
  loading: false
};

// Status automáticos - não requerem ação do usuário
// Quando o status estiver de RECEPTION_PENDING para baixo, o processo é automático
var AUTOMATIC_STATUSES = [
  'RECEPTION_PENDING',
  'RECEPTION_PROCESSING',
  'RECEPTION_DONE',
  'BILLING_PENDING',
  'BILLING_PROCESSING',
  'BILLING_DONE',
  'PROCESS_COMPLETED'
];

/**
 * Verifica se o status atual é um status automático
 * (não requer ação do usuário)
 */
function isAutomaticStatus(status) {
  return AUTOMATIC_STATUSES.indexOf(status) !== -1;
}

// ==========================================
// FUNÇÕES AUXILIARES
// ==========================================

/**
 * Extrai o xml_id da URL
 * Suporta formatos: /validacao/123 ou /validacao?xml_id=123
 */
function getXmlIdFromUrl() {
  // Tentar pegar da URL path: /validacao/123
  var pathMatch = window.location.pathname.match(/\/validacao\/(\d+)/);
  if (pathMatch) {
    return pathMatch[1];
  }

  // Tentar pegar da query string: ?xml_id=123
  var urlParams = new URLSearchParams(window.location.search);
  var xmlId = urlParams.get('xml_id') || urlParams.get('id');
  if (xmlId) {
    return xmlId;
  }

  return null;
}

function formatCurrency(value) {
  var number = Number(value);
  if (!Number.isFinite(number)) return '—';
  return number.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function formatOrderDate(value) {
  if (!value) return 'N/A';
  var raw = String(value);
  if (/^\d{8}$/.test(raw)) {
    return raw.slice(6, 8) + '/' + raw.slice(4, 6) + '/' + raw.slice(0, 4);
  }
  var parsed = new Date(raw);
  return Number.isNaN(parsed.getTime()) ? raw : parsed.toLocaleDateString('pt-BR');
}

function extractApiError(errorData, response) {
  return errorData?.detail || errorData?.message ||
    'Erro ' + response.status + ': ' + response.statusText;
}

function calculateTotal(items) {
  if (!items || !Array.isArray(items)) return 0;
  return items.reduce(function (acc, item) {
    var quantity = Number(item.quantidade);
    var unitPrice = Number(item.valorUnitario);
    if (!Number.isFinite(quantity) || !Number.isFinite(unitPrice)) return acc;
    return acc + (quantity * unitPrice);
  }, 0);
}

function toNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  var number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function numbersEqual(a, b) {
  var numberA = toNumber(a);
  var numberB = toNumber(b);
  return numberA !== null && numberB !== null &&
    Math.abs(numberA - numberB) < 0.0001;
}

function normalizedUnit(value) {
  if (!value) return null;
  var aliases = {
    UND: 'UN',
    UNID: 'UN',
    UNIDADE: 'UN',
    PCS: 'PC',
    KGS: 'KG',
    LTR: 'L'
  };
  var unit = String(value).trim().toUpperCase();
  return aliases[unit] || unit;
}

// ==========================================
// NAVEGAÇÃO
// ==========================================

function goBack() {
  // Voltar para a tela principal
  // Pode ser customizado conforme a URL da tela principal
  if (window.history.length > 1) {
    window.history.back();
  } else {
    window.location.href = '/';
  }
}

// ==========================================
// ESTADOS DA UI
// ==========================================

function showLoading() {
  document.getElementById('loadingSection').classList.remove('hidden');
  document.getElementById('errorSection').classList.add('hidden');
  hideAllContentSections();
}

function showError(message) {
  document.getElementById('loadingSection').classList.add('hidden');
  document.getElementById('errorSection').classList.remove('hidden');
  document.getElementById('errorMessage').textContent = message || 'Ocorreu um erro ao carregar os dados de validação.';
  hideAllContentSections();
}

function showContent() {
  document.getElementById('loadingSection').classList.add('hidden');
  document.getElementById('errorSection').classList.add('hidden');

  // Mostrar seções de conteúdo (exceto as que já estão ocultas)
  var sections = document.querySelectorAll('.content-section');
  for (var i = 0; i < sections.length; i++) {
    // Não mostrar seções que foram marcadas como hidden (ex: userActionsSection para status automáticos)
    if (!sections[i].classList.contains('hidden')) {
      sections[i].classList.add('visible');
    }
  }
}

function hideAllContentSections() {
  var sections = document.querySelectorAll('.content-section');
  for (var i = 0; i < sections.length; i++) {
    sections[i].classList.remove('visible');
  }
}

// ==========================================
// FETCH DE DADOS
// ==========================================

function fetchValidationData(xmlId) {
  // Usar a mesma origem da página
  var url = '/api/v1/xml/validacao/' + xmlId;

  return fetch(url, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
      'Content-Type': 'application/json'
    },
    credentials: 'same-origin'
  })
    .then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; })
          .then(function (errorData) {
            throw new Error(extractApiError(errorData, response));
          });
      }
      return response.json();
    });
}

function sendAction(action, payload) {
  var baseUrl = typeof API_BASE_URL !== 'undefined' && API_BASE_URL ? API_BASE_URL : '';
  var url = baseUrl + '/api/v1/xml/action';

  return fetch(url, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
      'Content-Type': 'application/json'
    },
    credentials: 'same-origin',
    body: JSON.stringify(payload)
  })
    .then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; })
          .then(function (errorData) {
            throw new Error(extractApiError(errorData, response));
          });
      }
      return response.json();
    });
}

// ==========================================
// INICIALIZAÇÃO
// ==========================================

function initValidation(xmlId) {
  if (!xmlId) {
    showError('ID do XML não informado.');
    return;
  }

  // Guardar o xml_id atual
  currentXmlId = xmlId;

  showLoading();

  fetchValidationData(xmlId)
    .then(function (data) {
      loadValidationData(data);
    })
    .catch(function (error) {
      console.error('Erro ao carregar dados:', error);
      showError(error.message);
    });
}

function retryLoad() {
  var xmlId = currentXmlId || getXmlIdFromUrl();
  initValidation(xmlId);
}

// ==========================================
// FUNÇÕES DE RENDERIZAÇÃO
// ==========================================

function renderXmlDataLegacy(xml) {
  var container = document.getElementById('xmlData');

  container.innerHTML =
    '<div class="info-grid">' +
    '<div class="info-item">' +
    '<span class="info-label">Número NF</span>' +
    '<span class="info-value highlight">' + (xml.numero || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Série</span>' +
    '<span class="info-value">' + (xml.serie || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Data Emissão</span>' +
    '<span class="info-value">' + (xml.dataEmissao || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Pedido Criado</span>' +
    '<span class="info-value highlight">' + (xml.pedidoRef) + '</span>' +
    '</div>' +
    '<div class="info-item full-width">' +
    '<span class="info-label">Fornecedor</span>' +
    '<span class="info-value">' + (xml.fornecedor || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">CNPJ</span>' +
    '<span class="info-value">' + (xml.cnpj || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Total Itens</span>' +
    '<span class="info-value">' + (xml.itens?.length || 0) + ' produto(s)</span>' +
    '</div>' +
    '</div>';
}

function renderXmlData(xml) {
  var container = document.getElementById('xmlData');
  var items = xml.itens || [];
  var historyHtml = renderEditHistory((currentValidationData || {}).editHistory || []);

  container.innerHTML =
    '<div class="info-grid">' +
    '<div class="info-item"><span class="info-label">Número NF</span>' +
    '<span class="info-value highlight">' +
    escapeHtml(xml.numero_nfe || xml.numero || 'N/A') + '</span></div>' +
    '<div class="info-item"><span class="info-label">Série</span>' +
    '<span class="info-value">' + escapeHtml(xml.serie || 'N/A') + '</span></div>' +
    '<div class="info-item"><span class="info-label">Data Emissão</span>' +
    '<span class="info-value">' + escapeHtml(xml.dataEmissao || 'N/A') + '</span></div>' +
    '<div class="info-item full-width"><span class="info-label">Fornecedor</span>' +
    '<span class="info-value">' + escapeHtml(xml.fornecedor || 'N/A') + '</span></div>' +
    '<div class="info-item"><span class="info-label">CNPJ</span>' +
    '<span class="info-value">' + escapeHtml(xml.cnpj || 'N/A') + '</span></div>' +
    '<div class="info-item"><span class="info-label">Valor Total</span>' +
    '<span class="info-value">' +
    formatCurrency(Number(xml.valor_total || calculateTotal(items))) + '</span></div>' +
    '<div class="info-item full-width"><span class="info-label">Chave de Acesso</span>' +
    '<span class="info-value key-value">' + escapeHtml(xml.chave_nfe || 'N/A') + '</span></div>' +
    '</div>' +
    '<div class="table-container"><table class="xml-items-table"><thead><tr>' +
    '<th>Código</th><th>Descrição</th><th>Quantidade</th><th>Unidade</th>' +
    '<th>Valor unitário</th><th>Valor total</th><th>CFOP</th></tr></thead><tbody>' +
    items.map(function (item) {
      return '<tr><td>' + escapeHtml(item.codigo) + '</td>' +
        '<td class="xml-item-description">' + escapeHtml(item.descricao) + '</td>' +
        '<td>' + escapeHtml(item.quantidade) + '</td>' +
        '<td>' + escapeHtml(item.unidade || '—') + '</td>' +
        '<td>' + formatCurrency(Number(item.valorUnitario || 0)) + '</td>' +
        '<td>' + formatCurrency(Number(item.valorTotal || 0)) + '</td>' +
        '<td>' + escapeHtml(item.cfop || '—') + '</td></tr>';
    }).join('') +
    '</tbody></table></div>' + historyHtml;
}

function renderEditHistory(history) {
  if (!history || !history.length) return '';
  return '<div class="xml-change-history"><h3>Correções administrativas</h3>' +
    history.map(function (change) {
      return '<div class="xml-change-row"><strong>' +
        escapeHtml(change.requested_by) + '</strong><span>' +
        new Date(change.created_at).toLocaleString('pt-BR') + '</span><span>' +
        escapeHtml((change.changed_fields || []).join(', ')) + '</span>' +
        (change.reason ? '<span>' + escapeHtml(change.reason) + '</span>' : '') +
        '</div>';
    }).join('') + '</div>';
}

function renderErpData(erp, found, selectionRequired, operationInProgress) {
  var container = document.getElementById('erpData');
  var card = document.getElementById('erpCard');

  if ((!found && !operationInProgress) || !erp) {
    card.classList.add('not-found');
    container.innerHTML =
      '<div class="not-found-icon">' +
      '<i class="fas fa-search"></i>' +
      '</div>' +
      '<p class="not-found-text">' +
      (selectionRequired
        ? 'Pedido ainda não confirmado. Selecione uma das opções abaixo.'
        : 'Pedido não encontrado no ERP') +
      '</p>';
    return;
  }

  card.classList.remove('not-found');


  

  container.innerHTML =
    '<div class="info-grid">' +
    '<div class="info-item">' +
    '<span class="info-label">Número Pedido</span>' +
    '<span class="info-value highlight">' + (erp.numero || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Número Recepção</span>' +
    '<span class="info-value highlight">' + (erp.numero_recepcao || 'Ainda não criada') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Número Fatura</span>' +
    '<span class="info-value highlight">' + (erp.numero_fatura || 'Ainda não criada') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Status</span>' +
    '<span class="info-value">' + (erp.status || 'N/A') + '</span>' +
    '</div>' +
    
    '<div class="info-item full-width">' +
    '<span class="info-label">Cliente</span>' +
    '<span class="info-value">' + (erp.cliente || 'N/A') + '</span>' +
    '</div>' +
    '<div class="info-item">' +
    '<span class="info-label">Total Itens</span>' +
    '<span class="info-value">' + (erp.itens?.length
      ? (erp.itens.length + ' item(ns) disponível(is)')
      : 'Itens ainda não disponíveis') + '</span>' +
    '</div>' +
    ((erp.itens?.length)
      ? '<div class="erp-items-summary full-width">' + erp.itens.map(function (item) {
          return '<span class="erp-item-chip">' +
            escapeHtml(item.codigo || '—') + ' · ' +
            escapeHtml(item.descricao || 'Sem descrição') + '</span>';
        }).join('') + '</div>'
      : '') +
    (operationInProgress
      ? '<div class="erp-progress-note"><i class="fas fa-spinner fa-spin"></i> ' +
        escapeHtml(erp.status || 'Processamento em andamento no Sage X3.') +
        '</div>'
      : '') +
    '</div>';
}

function isEqual(a, b) {
  return Math.abs(a - b) < 0.0001;
}

function renderComparison(xml, erp, found) {
  var section = document.getElementById('comparisonSection');
  var body = document.getElementById('comparisonBody');

  if (!found || !erp) {
    section.classList.add('hidden');
    section.classList.remove('visible');
    return;
  }

  section.classList.remove('hidden');

  // Criar mapa de itens do ERP
  var erpMap = {};
  (erp.itens || []).forEach(function (item) {
    erpMap[item.codigo] = item;
  });

  // Criar mapa de itens do XML
  var xmlMap = {};
  (xml.itens || []).forEach(function (item) {
    xmlMap[item.codigo] = item;
  });

  // Todos os códigos únicos
  var allCodesSet = {};
  Object.keys(xmlMap).forEach(function (k) { allCodesSet[k] = true; });
  Object.keys(erpMap).forEach(function (k) { allCodesSet[k] = true; });
  var allCodes = Object.keys(allCodesSet);

  var html = '';

  allCodes.forEach(function (codigo) {
    var xmlItem = xmlMap[codigo];
    var erpItem = erpMap[codigo];

    var status, rowClass, observation;
    var qtyXmlClass = '', qtyErpClass = '', valXmlClass = '', valErpClass = '';

    if (!xmlItem && erpItem) {
      status = '<span class="status-badge missing"><i class="fas fa-times"></i> Ausente</span>';
      rowClass = 'row-missing';
      observation = 'Produto não consta no XML';
    } else if (xmlItem && !erpItem) {
      status = '<span class="status-badge warning"><i class="fas fa-plus"></i> Extra</span>';
      rowClass = 'row-warning';
      observation = 'Produto não consta no pedido';
    } else if (!isEqual(xmlItem.quantidade, erpItem.quantidade)) {
      status = '<span class="status-badge warning"><i class="fas fa-exclamation"></i> Divergente</span>';
      rowClass = 'row-warning';
      observation = 'Diferença de ' + Math.abs(xmlItem.quantidade - erpItem.quantidade) + ' unidade(s)';
      qtyXmlClass = 'cell-highlight warning';
      qtyErpClass = 'cell-highlight warning';
    } else if (!isEqual(xmlItem.valorUnitario, erpItem.valorUnitario)) {
      status = '<span class="status-badge error"><i class="fas fa-dollar-sign"></i> Valor</span>';
      rowClass = 'row-error';
      var diff = xmlItem.valorUnitario - erpItem.valorUnitario;
      observation = 'Diferença de ' + formatCurrency(Math.abs(diff));
      valXmlClass = 'cell-highlight error';
      valErpClass = 'cell-highlight error';
    } else {
      status = '<span class="status-badge ok"><i class="fas fa-check"></i> OK</span>';
      rowClass = 'row-ok';
      observation = '—';
    }

    html +=
      '<tr class="' + rowClass + '">' +
      '<td>' + status + '</td>' +
      '<td>' + codigo + '</td>' +
      '<td>' + (xmlItem?.descricao || erpItem?.descricao || '—') + '</td>' +
      '<td class="' + qtyXmlClass + '">' + (xmlItem ? xmlItem.quantidade : '—') + '</td>' +
      '<td class="' + qtyErpClass + '">' + (erpItem ? erpItem.quantidade : '—') + '</td>' +
      '<td class="' + valXmlClass + '">' + (xmlItem ? formatCurrency(xmlItem.valorUnitario) : '—') + '</td>' +
      '<td class="' + valErpClass + '">' + (erpItem ? formatCurrency(erpItem.valorUnitario) : '—') + '</td>' +
      '<td>' + observation + '</td>' +
      '</tr>';
  });

  body.innerHTML = html;
}

function renderTotals(xml, erp, found) {
  var totalXmlEl = document.getElementById('totalXml');
  var totalErpEl = document.getElementById('totalErp');
  var totalDiffEl = document.getElementById('totalDiff');
  var diffCard = document.getElementById('diffCard');

  var totalXml = calculateTotal(xml.itens);
  totalXmlEl.textContent = formatCurrency(totalXml);

  if (!found || !erp) {
    totalErpEl.textContent = '—';
    totalDiffEl.textContent = '—';
    diffCard.className = 'total-card diff-total';
    return;
  }

  var totalErp = calculateTotal(erp.itens);
  totalErpEl.textContent = formatCurrency(totalErp);

  var diff = totalXml - totalErp;
  totalDiffEl.textContent = formatCurrency(Math.abs(diff));

  if (diff === 0) {
    diffCard.className = 'total-card diff-total ok';
    totalDiffEl.textContent = formatCurrency(0);
  } else if (Math.abs(diff) < 50) {
    diffCard.className = 'total-card diff-total warning';
  } else {
    diffCard.className = 'total-card diff-total error';
  }
}

/**
 * Renderiza a linha do tempo real retornada pelo backend.
 *
 * @param {Array<Object>} timeline Etapas com início, fim, status e erros.
 * @returns {void}
 */
function renderTimeline(timeline) {
  var container = document.getElementById('timelineList');
  if (!container) return;
  container.innerHTML = (timeline || []).map(function (item) {
    var icon = {
      completed: 'fa-check',
      current: 'fa-spinner fa-spin',
      waiting: 'fa-clock',
      retry: 'fa-rotate-right',
      error: 'fa-triangle-exclamation',
      not_applicable: 'fa-minus'
    }[item.status] || 'fa-circle';
    var times = [];
    if (item.started_at) {
      times.push('Início ' + new Date(item.started_at).toLocaleString('pt-BR'));
    }
    if (item.finished_at) {
      times.push('Fim ' + new Date(item.finished_at).toLocaleString('pt-BR'));
    }
    if (item.duration_ms != null) {
      times.push(formatDuration(item.duration_ms));
    }
    return '<div class="timeline-item ' + escapeHtml(item.status) + '">' +
      '<span class="timeline-marker"><i class="fas ' + icon + '"></i></span>' +
      '<div class="timeline-content"><strong>' + escapeHtml(item.title) +
      '</strong><p>' + escapeHtml(item.description) + '</p>' +
      (times.length ? '<small>' + escapeHtml(times.join(' · ')) + '</small>' : '') +
      (item.error ? '<div class="timeline-error">' + escapeHtml(item.error) + '</div>' : '') +
      '</div></div>';
  }).join('');
}

function renderProcessingFlow(data) {
  var stepsContainer = document.getElementById('flowSteps');
  var summary = document.getElementById('flowSummary');
  if (!stepsContainer || !summary) return;

  var classification = data.tipo_associacao === 'uso_consumo'
    ? 'USO E CONSUMO'
    : data.tipo_associacao === 'convencional'
      ? 'CONVENCIONAL'
      : 'Classificação pendente';
  var classificationClass = data.tipo_associacao === 'uso_consumo'
    ? 'consumption'
    : data.tipo_associacao === 'convencional'
      ? 'conventional'
      : '';
  summary.innerHTML =
    '<span class="flow-summary-badge ' + classificationClass + '">' +
    escapeHtml(classification) + '</span>' +
    '<span class="flow-summary-badge">Estabelecimento: ' +
    escapeHtml(data.estabelecimento || 'não definido') + '</span>' +
    '<span class="flow-summary-badge">YITF pendente: ' +
    escapeHtml((data.yitf_items || []).filter(function (item) {
      return item.status !== 'done';
    }).length) + ' artigo(s)</span>';

  var icons = {
    completed: 'fa-check',
    current: 'fa-spinner fa-spin',
    waiting: 'fa-clock',
    retry: 'fa-rotate-right',
    error: 'fa-triangle-exclamation',
    not_applicable: 'fa-minus'
  };
  var flowHtml = (data.flow || []).map(function (step) {
    return '<div class="flow-step ' + escapeHtml(step.status) + '">' +
      '<span class="flow-step-icon"><i class="fas ' +
      (icons[step.status] || 'fa-circle') + '"></i></span>' +
      '<div><strong>' + escapeHtml(step.title) + '</strong>' +
      '<p>' + escapeHtml(step.description || '') + '</p>' +
      (step.error ? '<div class="flow-step-error">' +
        escapeHtml(step.error) + '</div>' : '') + '</div>' +
      (step.technical_code ? '<code>' + escapeHtml(step.technical_code) +
        '</code>' : '') + '</div>';
  }).join('');
  if (data.tipo_associacao === 'uso_consumo' && (data.yitf_items || []).length) {
    flowHtml += '<div class="yitf-item-list"><h3>Artigos monitorados no YITF</h3>' +
      data.yitf_items.map(function (item) {
        return '<div class="yitf-item-row">' +
          '<div><strong>' + escapeHtml(item.itmref || 'Sem ITMREF') + '</strong>' +
          '<span>' + escapeHtml(item.description || 'Artigo sem descrição') + '</span>' +
          (item.error ? '<small>' + escapeHtml(item.error) + '</small>' : '') + '</div>' +
          '<span class="yitf-state ' + escapeHtml(item.status) + '">' +
          escapeHtml(item.status === 'done' ? 'Concluído' :
            item.status === 'error' ? 'Erro' :
            item.status === 'processing' ? 'Em andamento' :
            item.status === 'pending' ? 'Pendente' : 'Não aplicável') +
          '</span>' +
          (item.status === 'error'
            ? '<button type="button" class="yitf-correct-btn" data-yitf-item-id="' +
              item.xml_item_id + '" data-itmref="' +
              escapeHtml(item.itmref || '') + '" data-description="' +
              escapeHtml(item.description || '') + '">Corrigir</button>'
            : '') +
          '</div>';
      }).join('') + '</div>';
  }
  stepsContainer.innerHTML = flowHtml;
  stepsContainer.querySelectorAll('[data-yitf-item-id]').forEach(function (button) {
    button.addEventListener('click', function () {
      openYitfCorrection(
        Number(button.dataset.yitfItemId),
        button.dataset.itmref,
        button.dataset.description
      );
    });
  });
}

function renderAdminFlow(data) {
  var section = document.getElementById('adminFlowSection');
  var container = document.getElementById('adminFlowActions');
  var actions = data.available_actions || [];
  if (!section || !container) return;
  section.classList.toggle('hidden', actions.length === 0);
  container.innerHTML = actions.map(function (action) {
    return '<button type="button" class="' + escapeHtml(action.action) + '" ' +
      'data-flow-action="' + escapeHtml(action.action) + '" ' +
      'data-event-type="' + escapeHtml(action.event_type || '') + '" ' +
      'data-event-id="' + escapeHtml(action.event_id || '') + '">' +
      '<i class="fas ' + (action.action === 'reprocess' ? 'fa-rotate-right' : 'fa-play') +
      '"></i> ' + escapeHtml(action.label) + '</button>';
  }).join('');
  container.querySelectorAll('[data-flow-action]').forEach(function (button) {
    button.addEventListener('click', function () {
      executeAdminFlowAction({
        action: button.dataset.flowAction,
        eventType: button.dataset.eventType,
        eventId: button.dataset.eventId || null,
        label: button.textContent.trim()
      });
    });
  });
}

async function executeAdminFlowAction(action) {
  var requestedBy = document.getElementById('adminRequestedBy').value.trim();
  if (!requestedBy) {
    showToast('warning', 'Responsável obrigatório',
      'Informe quem está solicitando a operação.');
    document.getElementById('adminRequestedBy').focus();
    return;
  }
  action.requestedBy = requestedBy;
  pendingAdminFlowAction = action;
  document.getElementById('modalHeader').className = 'modal-header info';
  document.getElementById('modalTitle').textContent = action.label;
  document.getElementById('modalMessage').textContent =
    'A operação será executada como uma nova etapa do Outbox.';
  document.getElementById('modalDetails').innerHTML =
    '<strong>Responsável:</strong> ' + escapeHtml(requestedBy) +
    '<br><strong>Etapa:</strong> ' + escapeHtml(action.eventType || 'Reprocessar etapa');
  document.getElementById('modalOverlay').classList.add('active');
}

async function executeAdminFlowRequest(action) {
  var requestedBy = action.requestedBy;
  var endpoint = action.action === 'reprocess'
    ? '/api/v1/xml/validacao/' + currentXmlId + '/reprocess'
    : '/api/v1/xml/validacao/' + currentXmlId + '/advance';
  var body = action.action === 'reprocess'
    ? {
        requested_by: requestedBy,
        event_id: action.eventId ? Number(action.eventId) : null
      }
    : {
        requested_by: requestedBy,
        event_type: action.eventType
      };
  var response = await AdminToken.fetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify(body)
  });
  if (!response) return;
  var result = await response.json().catch(function () { return {}; });
  if (!response.ok) {
    showToast('error', 'Operação bloqueada',
      result.detail || 'Não foi possível executar a etapa.');
    return;
  }
  showToast('success', 'Etapa agendada',
    result.message || 'A nova execução foi criada no Outbox.');
  setTimeout(function () { initValidation(currentXmlId); }, 800);
}

function openYitfCorrection(itemId, itmref, description) {
  currentYitfCorrectionItem = itemId;
  document.getElementById('yitfCorrectionItmref').value = itmref || '';
  document.getElementById('yitfCorrectionStofcy').value =
    (currentValidationData && currentValidationData.estabelecimento) || '';
  document.getElementById('yitfCorrectionDescription').value = description || '';
  document.getElementById('yitfCorrectionRequestedBy').value =
    document.getElementById('adminRequestedBy').value || '';
  document.getElementById('yitfCorrectionReason').value = '';
  document.getElementById('yitfCorrectionFeedback').textContent = '';
  document.getElementById('yitfCorrectionModalOverlay').classList.add('active');
}

function hideYitfCorrection() {
  document.getElementById('yitfCorrectionModalOverlay').classList.remove('active');
  currentYitfCorrectionItem = null;
}

async function saveYitfCorrection() {
  var feedback = document.getElementById('yitfCorrectionFeedback');
  var requestedBy = document.getElementById('yitfCorrectionRequestedBy').value.trim();
  var itmref = document.getElementById('yitfCorrectionItmref').value.trim();
  var stofcy = document.getElementById('yitfCorrectionStofcy').value.trim();
  if (!requestedBy || !itmref || !stofcy || !currentYitfCorrectionItem) {
    feedback.textContent = 'Responsável, ITMREF e STOFCY são obrigatórios.';
    return;
  }
  var response = await AdminToken.fetch(
    '/api/v1/xml/validacao/' + currentXmlId + '/yitf/' +
      currentYitfCorrectionItem,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        requested_by: requestedBy,
        reason: document.getElementById('yitfCorrectionReason').value.trim() || null,
        itmref: itmref,
        stofcy: stofcy,
        description:
          document.getElementById('yitfCorrectionDescription').value.trim() || null
      })
    }
  );
  if (!response) return;
  var result = await response.json().catch(function () { return {}; });
  if (!response.ok) {
    feedback.textContent = result.detail || 'Não foi possível corrigir os dados.';
    return;
  }
  hideYitfCorrection();
  showToast('success', 'Dados corrigidos', result.message);
  setTimeout(function () { initValidation(currentXmlId); }, 700);
}

function formatDuration(milliseconds) {
  var seconds = Math.max(0, Math.round(Number(milliseconds) / 1000));
  if (seconds < 60) return seconds + ' s';
  var minutes = Math.floor(seconds / 60);
  return minutes + ' min ' + (seconds % 60) + ' s';
}

function renderUserActions(validationResult, canUnlinkOrder) {
  var container = document.getElementById('userActionsButtons');
  var buttonsHtml = '';

  console.log('Renderizando ações para status:', validationResult.type);

  switch (validationResult.type) {
    case 'success':
      buttonsHtml =
        '<button class="action-btn accept" data-action="accept" data-requires-confirm="true">' +
        '<i class="fas fa-check-circle"></i>' +
        'Aceitar e Faturar' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar' +
        '</button>';
      break;

    case 'missing_products':
      buttonsHtml =
        '<button class="action-btn partial" data-action="partial_accept" data-requires-confirm="true">' +
        '<i class="fas fa-check-double"></i>' +
        'Aceitar Parcialmente' +
        '</button>' +
        '<button class="action-btn pending" data-action="pending" data-requires-observation="true">' +
        '<i class="fas fa-clock"></i>' +
        'Aguardar Entrega' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar XML' +
        '</button>';
      break;

    case 'quantity_diff':
      buttonsHtml =
        '<button class="action-btn accept" data-action="accept_with_diff" data-requires-confirm="true">' +
        '<i class="fas fa-check"></i>' +
        'Aceitar com Divergência' +
        '</button>' +
        '<button class="action-btn review" data-action="request_review" data-requires-observation="true">' +
        '<i class="fas fa-search"></i>' +
        'Solicitar Revisão' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar' +
        '</button>';
      break;

    case 'value_diff':
      buttonsHtml =
        '<button class="action-btn accept" data-action="accept_new_values" data-requires-confirm="true">' +
        '<i class="fas fa-dollar-sign"></i>' +
        'Aceitar Novos Valores' +
        '</button>' +
        '<button class="action-btn review" data-action="negotiate" data-requires-observation="true">' +
        '<i class="fas fa-handshake"></i>' +
        'Solicitar Negociação' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar' +
        '</button>';
      break;

    case 'not_found':
      buttonsHtml =
        '<button class="action-btn create" data-action="create_order" data-requires-confirm="true">' +
        '<i class="fas fa-plus-circle"></i>' +
        'Criar Novo Pedido' +
        '</button>' +
        '<button class="action-btn review" data-action="search_manual" data-requires-manual-order="true">' +
        '<i class="fas fa-keyboard"></i>' +
        'Inserir Manualmente' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar XML' +
        '</button>';
      break;

    case 'order_selection_required':
      buttonsHtml =
        '<button class="action-btn create" data-action="create_order" data-requires-confirm="true">' +
        '<i class="fas fa-plus-circle"></i>' +
        'Criar novo pedido com os itens do XML' +
        '</button>' +
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar XML' +
        '</button>';
      break;

    default:
      buttonsHtml =
        '<button class="action-btn reject" data-action="reject" data-requires-observation="true">' +
        '<i class="fas fa-times-circle"></i>' +
        'Rejeitar' +
        '</button>';
  }

  if (canUnlinkOrder) {
    buttonsHtml +=
      '<button class="action-btn unlink" data-action="unlink_order" data-requires-confirm="true">' +
      '<i class="fas fa-link-slash"></i>' +
      'Desassociar pedido' +
      '</button>';
  }

  container.innerHTML = buttonsHtml;

  // Adicionar event listeners aos botões
  var buttons = container.querySelectorAll('.action-btn');
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].addEventListener('click', handleActionClick);
  }
}

// ==========================================
// LÓGICA DE VALIDAÇÃO
// ==========================================

function validateData(xml, erp, found, itemStatuses) {
  if (!found || !erp) {
    return { type: 'not_found' };
  }

  var valueDiff = 0;
  var quantityDiff = 0;
  var multipleDiff = 0;

  for (var i = 0; i < (itemStatuses || []).length; i++) {
    var item = itemStatuses[i];
    switch (item.status) {
      case 'divergencia_valor':
        valueDiff++;
        break;
      case 'divergencia_quantidade':
        quantityDiff++;
        break;
      case 'divergencia_multipla':
        multipleDiff++;
        break;
    }
  }

  if (multipleDiff > 0) {
    return { type: 'multiple_diff', count: multipleDiff };
  }

  if (valueDiff > 0) {
    return { type: 'value_diff', count: valueDiff };
  }

  if (quantityDiff > 0) {
    return { type: 'quantity_diff', count: quantityDiff };
  }

  return { type: 'success' };
}

// ==========================================
// CARREGAMENTO DE DADOS
// ==========================================

function loadValidationData(data) {
  // Validar dados (se o backend não enviar validationResult)
  var validationResult = data.validationResult || validateData(data.xml, data.erp, data.found);
  var selectionRequired = validationResult.type === 'order_selection_required';
  var operationInProgress = data.operation_in_progress === true;
  var currentStatus = (data.erp && data.erp.status) ? data.erp.status : null;

  currentValidationData = {
    xmlId: currentXmlId,
    xml: data.xml,
    erp: data.erp,
    found: data.found,
    validationResult: validationResult,
    status: currentStatus,
    canUnlinkOrder: data.can_unlink_order === true,
    operationInProgress: operationInProgress,
    editHistory: data.edit_history || [],
    estabelecimento: data.estabelecimento || null
  };

  // Renderizar dados do XML
  renderXmlData(data.xml);

  // Renderizar dados do ERP
  renderErpData(data.erp, data.found, selectionRequired, operationInProgress);

  // Renderizar componentes
  renderProcessingFlow(data);
  renderAdminFlow(data);
  renderTimeline(data.timeline || []);
  renderComparison(data.xml, data.erp, data.found);
  renderTotals(data.xml, data.erp, data.found);
  renderOrderSelection(selectionRequired);


  var userActionsSection = document.getElementById('userActionsSection');
  userActionsSection.classList.add('hidden');
  userActionsSection.classList.remove('visible');
  if (
    currentValidationData.operationInProgress ||
    (currentStatus && isAutomaticStatus(currentStatus))
  ) {
    // Esconder seção "Ação Requerida" para status automáticos
  } else {
    // Mostrar seção "Ação Requerida" para status que requerem intervenção
    userActionsSection.classList.remove('hidden');
    renderUserActions(validationResult, currentValidationData.canUnlinkOrder);
  }

  // Mostrar conteúdo
  showContent();
}

// ==========================================
// SELEÇÃO MANUAL DE PEDIDO
// ==========================================

function hideOrderSelectionStates() {
  ['orderSelectionLoading', 'orderSelectionError', 'orderSelectionEmpty', 'orderSelectionList']
    .forEach(function (id) {
      document.getElementById(id).classList.add('hidden');
    });
}

function renderOrderSelection(required) {
  var section = document.getElementById('orderSelectionSection');

  if (!required) {
    section.classList.add('hidden');
    section.classList.remove('visible');
    return;
  }

  pendingManualOrder = null;
  orderSelectionState = {
    page: 1,
    pageSize: 25,
    cursors: [null],
    nextCursor: null,
    hasMore: false,
    loading: false,
    currentOrders: []
  };
  section.classList.remove('hidden');
  section.classList.add('visible');
  loadPurchaseOrders(null);
}

function updateOrderPagination() {
  document.getElementById('orderSelectionPrev').disabled =
    orderSelectionState.loading || orderSelectionState.page <= 1;
  document.getElementById('orderSelectionNext').disabled =
    orderSelectionState.loading || !orderSelectionState.hasMore;
  document.getElementById('orderSelectionPage').textContent =
    'Página ' + orderSelectionState.page;
}

function loadPurchaseOrders(cursor) {
  if (orderSelectionState.loading || !currentXmlId) return;

  orderSelectionState.loading = true;
  hideOrderSelectionStates();
  document.getElementById('orderSelectionLoading').classList.remove('hidden');
  updateOrderPagination();

  var params = new URLSearchParams({
    page: String(orderSelectionState.page),
    page_size: String(orderSelectionState.pageSize)
  });
  if (cursor) params.set('cursor', cursor);

  fetch(
    '/api/v1/xml/validacao/' + encodeURIComponent(currentXmlId) +
    '/purchase-orders?' + params.toString(),
    {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      credentials: 'same-origin'
    }
  )
    .then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; })
          .then(function (errorData) {
            throw new Error(extractApiError(errorData, response));
          });
      }
      return response.json();
    })
    .then(function (data) {
      orderSelectionState.loading = false;
      orderSelectionState.currentOrders = data.orders || [];
      orderSelectionState.nextCursor = data.next_cursor || null;
      orderSelectionState.hasMore = Boolean(data.has_more);
      hideOrderSelectionStates();

      if (!orderSelectionState.currentOrders.length) {
        document.getElementById('orderSelectionEmpty').classList.remove('hidden');
      } else {
        renderPurchaseOrderRows(orderSelectionState.currentOrders);
        document.getElementById('orderSelectionList').classList.remove('hidden');
      }
      updateOrderPagination();
    })
    .catch(function (error) {
      orderSelectionState.loading = false;
      hideOrderSelectionStates();
      document.getElementById('orderSelectionErrorMessage').textContent =
        error.message || 'Falha ao consultar o ERP.';
      document.getElementById('orderSelectionError').classList.remove('hidden');
      updateOrderPagination();
    });
}

function renderPurchaseOrderRows(orders) {
  var body = document.getElementById('orderSelectionBody');
  body.innerHTML = orders.map(function (order, index) {
    var score = order.compatibility_score == null
      ? 'Não calculável'
      : (Number(order.compatibility_score) * 100).toFixed(1) + '%';
    var usoConsumo = order.modo_associacao === 'uso_consumo';
    var financialScore = order.compatibilidade_financeira == null
      ? null
      : (Number(order.compatibilidade_financeira) * 100).toFixed(1) + '%';
    var matchStatus = {
      compatible: 'Compatível',
      divergent: 'Divergente',
      without_match: 'Sem correspondência',
      not_calculated: 'Não calculado'
    }[order.match_status] || order.match_status;
    return '<tr class="order-main-row ' + (order.is_best_match ? 'best-match' : '') +
      '" data-order-row="' + index + '">' +
      '<td><strong>' + escapeHtml(order.numero) + '</strong>' +
      (order.is_best_match
        ? '<span class="best-match-badge"><i class="fas fa-star"></i> Melhor correspondência</span>'
        : '') + '</td>' +
      '<td>' + escapeHtml(formatOrderDate(order.data_pedido)) + '</td>' +
      '<td>' + escapeHtml(order.codigo_fornecedor) + '</td>' +
      '<td>' + (order.valor_total == null
        ? 'N/A'
        : escapeHtml(formatCurrency(Number(order.valor_total)))) + '</td>' +
      '<td><strong>' + escapeHtml(score) + '</strong><span class="order-item-meta">' +
      escapeHtml(matchStatus) +
      (usoConsumo ? ' · Uso e consumo' : '') + '</span>' +
      (financialScore ? '<span class="order-item-meta">Financeiro: ' +
        escapeHtml(financialScore) + '</span>' : '') + '</td>' +
      '<td>' + (usoConsumo
        ? 'Regra financeira · sem associação individual obrigatória'
        : escapeHtml(order.matched_items || 0) + ' compatível(is) · ' +
          escapeHtml(order.divergent_items || 0) + ' divergente(s)') + '</td>' +
      '<td><div class="order-actions">' +
      '<button type="button" class="order-items-toggle-btn" data-order-index="' +
      index + '" aria-expanded="false" aria-controls="order-items-' + index + '">' +
      '<i class="fas fa-chevron-down"></i> Ver itens</button>' +
      '</div></td>' +
      '</tr>' +
      '<tr class="order-details-row hidden" id="order-items-' + index +
      '" data-order-details-index="' + index + '">' +
      '<td colspan="7">' +
      '<div class="order-details-content" aria-live="polite"></div>' +
      '</td>' +
      '</tr>';
  }).join('');

  body.querySelectorAll('.order-items-toggle-btn').forEach(function (button) {
    button.addEventListener('click', function () {
      var index = Number(button.getAttribute('data-order-index'));
      var order = orderSelectionState.currentOrders[index];
      if (!order) return;
      toggleOrderItems(order, index, button);
    });
  });

}

function orderItemsCacheKey(orderNumber) {
  return String(currentXmlId) + ':' + String(orderNumber);
}

function orderDetailsContainer(index) {
  var row = document.querySelector(
    '[data-order-details-index="' + index + '"] .order-details-content'
  );
  return row || null;
}

function toggleOrderItems(order, index, button) {
  var detailsRow = document.querySelector(
    '[data-order-details-index="' + index + '"]'
  );
  if (!detailsRow) return;

  var willOpen = detailsRow.classList.contains('hidden');
  detailsRow.classList.toggle('hidden', !willOpen);
  button.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
  button.innerHTML = willOpen
    ? '<i class="fas fa-chevron-up"></i> Recolher itens'
    : '<i class="fas fa-chevron-down"></i> Ver itens';

  if (!willOpen) return;

  var cacheKey = orderItemsCacheKey(order.numero);
  if (orderItemsCache[cacheKey]) {
    renderOrderItemsComparison(
      index,
      orderItemsCache[cacheKey],
      currentValidationData?.xml?.itens || []
    );
    return;
  }

  loadOrderItems(order, index);
}

function loadOrderItems(order, index) {
  var cacheKey = orderItemsCacheKey(order.numero);
  var state = orderDetailsState[cacheKey] || {};
  if (state.loading) return;

  var container = orderDetailsContainer(index);
  if (!container) return;

  orderDetailsState[cacheKey] = { loading: true, error: null };
  container.innerHTML =
    '<div class="order-items-loading">' +
    '<div class="loading-spinner"></div>' +
    '<span>Consultando itens do pedido ' + escapeHtml(order.numero) +
    ' no X3...</span>' +
    '</div>';

  fetch(
    '/api/v1/xml/validacao/' + encodeURIComponent(currentXmlId) +
    '/purchase-orders/' + encodeURIComponent(order.numero) + '/items',
    {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      credentials: 'same-origin'
    }
  )
    .then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; })
          .then(function (errorData) {
            throw new Error(extractApiError(errorData, response));
          });
      }
      return response.json();
    })
    .then(function (data) {
      orderItemsCache[cacheKey] = data;
      orderDetailsState[cacheKey] = { loading: false, error: null };
      var currentOrder = orderSelectionState.currentOrders[index];
      if (!currentOrder || currentOrder.numero !== order.numero) return;
      renderOrderItemsComparison(
        index,
        data,
        currentValidationData?.xml?.itens || []
      );
    })
    .catch(function (error) {
      orderDetailsState[cacheKey] = {
        loading: false,
        error: error.message || 'Não foi possível consultar os itens do pedido.'
      };
      var currentOrder = orderSelectionState.currentOrders[index];
      if (!currentOrder || currentOrder.numero !== order.numero) return;
      var currentContainer = orderDetailsContainer(index);
      if (!currentContainer) return;
      currentContainer.innerHTML =
        '<div class="order-items-error">' +
        '<i class="fas fa-exclamation-triangle"></i>' +
        '<div><strong>Não foi possível carregar os itens.</strong>' +
        '<p>' + escapeHtml(orderDetailsState[cacheKey].error) + '</p>' +
        '<button type="button" class="order-items-retry-btn">' +
        '<i class="fas fa-redo"></i> Tentar novamente</button></div>' +
        '</div>';
      var retryButton = currentContainer.querySelector('.order-items-retry-btn');
      if (retryButton) {
        retryButton.addEventListener('click', function () {
          loadOrderItems(order, index);
        });
      }
    });
}

function orderItemLineTotal(item, isX3) {
  var explicitTotal = toNumber(item.valor_total);
  if (explicitTotal !== null) {
    return { value: explicitTotal, calculated: Boolean(item.valor_total_calculado) };
  }
  var xmlTotal = toNumber(item.valorTotal);
  if (xmlTotal !== null) return { value: xmlTotal, calculated: false };
  var quantity = toNumber(item.quantidade);
  var unitPrice = toNumber(item.valorUnitario ?? item.valor_unitario);
  if (quantity === null || unitPrice === null) {
    return { value: null, calculated: false };
  }
  return { value: quantity * unitPrice, calculated: Boolean(isX3) };
}

/**
 * Verifica se existe ao menos uma linha do lado oposto com os mesmos dados
 * numéricos objetivos.
 *
 * Este indicador é apenas visual. Ele não escolhe, reserva ou confirma a
 * associação XML × X3; essa decisão pertence ao assigner global do backend.
 * Quantidade, preço, total e unidade compatível são avaliados. Código e CFOP
 * não são critérios obrigatórios.
 *
 * @param {Object} item Linha XML ou X3 que será avaliada.
 * @param {Array<Object>} oppositeItems Linhas do lado oposto.
 * @param {string} source Indica se o item atual vem de "xml" ou "x3".
 * @returns {boolean} Verdadeiro quando existe um par numericamente compatível.
 */
function objectiveMatchExists(item, oppositeItems, source) {
  var quantity = toNumber(item.quantidade);
  var unitPrice = toNumber(source === 'xml' ? item.valorUnitario : item.valor_unitario);
  var unit = normalizedUnit(item.unidade);
  var total = orderItemLineTotal(item, source === 'x3').value;

  return (oppositeItems || []).some(function (other) {
    var otherQuantity = toNumber(other.quantidade);
    var otherUnitPrice = toNumber(
      source === 'xml' ? other.valor_unitario : other.valorUnitario
    );
    var otherUnit = normalizedUnit(other.unidade);
    var otherTotal = orderItemLineTotal(other, source === 'xml').value;
    var unitCompatible = !unit || !otherUnit || unit === otherUnit;
    return numbersEqual(quantity, otherQuantity) &&
      numbersEqual(unitPrice, otherUnitPrice) &&
      numbersEqual(total, otherTotal) &&
      unitCompatible;
  });
}

/**
 * Classifica visualmente um campo numérico em relação às linhas opostas.
 *
 * Args:
 *   value: Valor do campo atual.
 *   oppositeItems: Linhas disponíveis para comparação.
 *   field: Campo comparado: "quantity", "price", "total" ou "unit".
 *   normalizer: Função opcional usada para normalizar unidades.
 *
 * Returns:
 *   boolean|null: Verdadeiro/falso para existência de par, ou nulo quando o
 *   valor atual está ausente.
 */
function hasNumericPeer(value, oppositeItems, field, normalizer) {
  var current = normalizer ? normalizer(value) : toNumber(value);
  if (current === null) return null;
  var candidates = (oppositeItems || []).map(function (other) {
    return field === 'unit'
      ? normalizer(other.unidade)
      : toNumber(field === 'price'
        ? (other.valorUnitario ?? other.valor_unitario)
        : field === 'total'
          ? orderItemLineTotal(other, other.valor_unitario !== undefined).value
          : other.quantidade);
  }).filter(function (candidate) {
    return candidate !== null;
  });
  if (!candidates.length) return null;
  return candidates.some(function (candidate) {
    return field === 'unit' ? candidate === current : numbersEqual(current, candidate);
  });
}

function numericPeerClass(peerStatus) {
  if (peerStatus === null) return 'numeric-unknown';
  return peerStatus ? 'numeric-match' : 'numeric-diff';
}

function orderItemsTable(items, source, oppositeItems) {
  if (!items || !items.length) {
    return '<div class="order-items-empty">Nenhum item disponível.</div>';
  }

  var rows = items.map(function (item) {
    var code = source === 'xml' ? item.codigo : item.codigo;
    var description = item.descricao || '—';
    var quantity = item.quantidade;
    var unit = item.unidade || '—';
    var unitPrice = source === 'xml' ? item.valorUnitario : item.valor_unitario;
    var lineTotal = orderItemLineTotal(item, source === 'x3');
    var exactObjective = objectiveMatchExists(item, oppositeItems, source);

    var quantityClass = numericPeerClass(
      hasNumericPeer(quantity, oppositeItems, 'quantity')
    );
    var unitClass = numericPeerClass(
      hasNumericPeer(item.unidade, oppositeItems, 'unit', normalizedUnit)
    );
    var priceClass = numericPeerClass(
      hasNumericPeer(unitPrice, oppositeItems, 'price')
    );
    var totalClass = numericPeerClass(
      hasNumericPeer(lineTotal.value, oppositeItems, 'total')
    );

    var metadata = [
      code ? 'Código: ' + escapeHtml(code) : null,
      item.cfop ? 'CFOP: ' + escapeHtml(item.cfop) : (
        item.codigo_fiscal ? 'CFOP: ' + escapeHtml(item.codigo_fiscal) : null
      ),
      source === 'x3' && item.linha != null
        ? 'Linha: ' + escapeHtml(item.linha)
        : null
    ].filter(Boolean).join(' · ');

    return '<tr>' +
      '<td><div class="order-item-description">' +
      escapeHtml(description) +
      (metadata ? '<span class="order-item-meta">' + metadata + '</span>' : '') +
      (exactObjective
        ? '<span class="numeric-match-badge"><i class="fas fa-check"></i> ' +
          'Dados numéricos iguais</span>'
        : '') +
      '</div></td>' +
      '<td class="' + quantityClass + '">' + escapeHtml(quantity ?? '—') + '</td>' +
      '<td class="' + unitClass + '">' + escapeHtml(unit) + '</td>' +
      '<td class="' + priceClass + '">' +
      (unitPrice == null ? '—' : escapeHtml(formatCurrency(unitPrice))) +
      '</td>' +
      '<td class="' + totalClass + '">' +
      (lineTotal.value == null ? '—' : escapeHtml(formatCurrency(lineTotal.value))) +
      (lineTotal.calculated
        ? '<span class="calculated-total-label">calculado</span>'
        : '') +
      '</td>' +
      '</tr>';
  }).join('');

  return '<div class="order-items-table-container">' +
    '<table class="order-items-table"><thead><tr>' +
    '<th>Produto</th><th>Qtd.</th><th>Un.</th>' +
    '<th>Valor unitário</th><th>Total</th>' +
    '</tr></thead><tbody>' + rows + '</tbody></table></div>';
}

function renderOrderItemsComparison(index, orderData, xmlItems) {
  var container = orderDetailsContainer(index);
  if (!container) return;

  var x3Items = orderData?.items || [];
  var usageConsumption = orderData?.modo_associacao === 'uso_consumo';
  var associationEditor = usageConsumption
    ? '<div class="order-items-empty"><strong>Pedido de uso e consumo</strong>' +
      '<p>Não é necessário associar cada produto da nota a uma linha do pedido. ' +
      'O processamento usará a regra financeira e atualizará a composição.</p></div>'
    : renderManualAssociationEditor(index, orderData, xmlItems, x3Items);
  container.innerHTML =
    '<div class="order-items-panel-header">' +
    '<div><strong>Comparação dos produtos</strong>' +
    '<p>Os indicadores numéricos não alteram a associação do pedido.</p></div>' +
    '<span class="order-items-count">Pedido ' +
    escapeHtml(orderData?.numero_pedido || '') + ' · ' +
    x3Items.length + ' item(ns)</span>' +
    '</div>' +
    '<div class="order-items-grid">' +
    '<section class="order-items-column xml-items-column">' +
    '<h4><i class="fas fa-file-code"></i> Itens da nota fiscal (XML)</h4>' +
    orderItemsTable(xmlItems, 'xml', x3Items) +
    '</section>' +
    '<section class="order-items-column x3-items-column">' +
    '<h4><i class="fas fa-database"></i> Itens do pedido (X3)</h4>' +
    orderItemsTable(x3Items, 'x3', xmlItems) +
    '</section>' +
    '</div>' +
    associationEditor;

  bindManualAssociationControls(index, orderData);
}

/**
 * Monta o editor de associação manual XML × X3.
 *
 * As sugestões e associações salvas vêm do backend. O editor apenas permite
 * revisar a decisão, sem recalcular critérios localmente.
 *
 * @param {number} index Índice do pedido na listagem.
 * @param {Object} orderData Resposta de itens do pedido.
 * @param {Array<Object>} xmlItems Itens da nota.
 * @param {Array<Object>} x3Items Linhas disponíveis do pedido.
 * @returns {string} HTML do editor.
 */
function renderManualAssociationEditor(index, orderData, xmlItems, x3Items) {
  var cacheKey = orderItemsCacheKey(orderData.numero_pedido);
  var state = manualAssociationState[cacheKey] || {};
  var suggested = {};
  var saved = {};
  (orderData.suggestions || []).forEach(function (item) {
    suggested[item.xml_item_id] = item.order_line;
  });
  (orderData.saved_associations || []).forEach(function (item) {
    saved[item.xml_item_id] = item.order_line;
  });

  var rows = (xmlItems || []).map(function (item) {
    var selected = state[item.id];
    if (selected === undefined) selected = saved[item.id];
    if (selected === undefined) selected = suggested[item.id];
    var options = '<option value="">Sem associação</option>' + x3Items.map(function (line) {
      var lineTotal = orderItemLineTotal(line, true).value;
      var description = line.descricao || 'Linha X3';
      var label = 'Linha ' + line.linha + ' · ' + description +
        ' · Qtd ' + line.quantidade +
        ' · ' + (line.valor_unitario == null
          ? 'valor N/A'
          : formatCurrency(Number(line.valor_unitario))) +
        (lineTotal == null ? '' : ' · Total ' + formatCurrency(lineTotal));
      return '<option value="' + escapeHtml(line.linha) + '"' +
        (Number(selected) === Number(line.linha) ? ' selected' : '') + '>' +
        escapeHtml(label) + '</option>';
    }).join('');

    return '<tr class="' + (selected ? '' : 'association-missing') + '">' +
      '<td>' + escapeHtml(item.descricao || 'Sem descrição') +
      '<span class="order-item-meta">ID ' + escapeHtml(item.id || '—') +
      ' · Qtd ' + escapeHtml(item.quantidade ?? '—') +
      ' · ' + escapeHtml(item.unidade || 'N/A') + '</span></td>' +
      '<td><select class="manual-association-select" data-xml-item-id="' +
      escapeHtml(item.id) + '">' + options + '</select></td>' +
      '</tr>';
  }).join('');

  return '<div class="manual-association-panel" data-association-index="' +
    index + '">' +
    '<div class="manual-association-header">' +
    '<div><strong>Associação manual dos itens</strong>' +
    '<p>As sugestões vêm do matcher global. Ajuste quando necessário.</p></div>' +
    (orderData.ambiguous
      ? '<span class="association-warning"><i class="fas fa-triangle-exclamation"></i> Associação ambígua</span>'
      : '') +
    '</div>' +
    '<div class="table-container"><table class="manual-association-table">' +
    '<thead><tr><th>Produto XML</th><th>Linha X3 selecionada</th></tr></thead>' +
    '<tbody>' + rows + '</tbody></table></div>' +
    '<div class="manual-association-actions">' +
    '<button type="button" class="action-btn save-association">' +
    '<i class="fas fa-floppy-disk"></i> Salvar associações</button>' +
    '<button type="button" class="action-btn accept confirm-associations">' +
    '<i class="fas fa-check"></i> Confirmar pedido</button>' +
    '<button type="button" class="action-btn unlink update-all-items">' +
    '<i class="fas fa-rotate"></i> Atualizar todos os itens do pedido com os dados do XML</button>' +
    '</div></div>';
}

/**
 * Liga os controles do editor de associação do pedido.
 *
 * @param {number} index Índice do pedido.
 * @param {Object} orderData Dados do pedido e sugestões.
 * @returns {void}
 */
function bindManualAssociationControls(index, orderData) {
  var panel = document.querySelector(
    '[data-association-index="' + index + '"]'
  );
  if (!panel || typeof panel.querySelectorAll !== 'function') return;
  var cacheKey = orderItemsCacheKey(orderData.numero_pedido);
  manualAssociationState[cacheKey] = manualAssociationState[cacheKey] || {};

  panel.querySelectorAll('.manual-association-select').forEach(function (select) {
    select.addEventListener('change', function () {
      var xmlItemId = select.getAttribute('data-xml-item-id');
      var selectedLine = select.value;
      var duplicate = false;
      panel.querySelectorAll('.manual-association-select').forEach(function (other) {
        if (other !== select && selectedLine && other.value === selectedLine) {
          duplicate = true;
        }
      });
      if (duplicate) {
        select.value = '';
        showToast(
          'warning',
          'Linha já utilizada',
          'Cada linha do pedido pode ser associada a apenas um item XML.'
        );
        delete manualAssociationState[cacheKey][xmlItemId];
        return;
      }
      if (selectedLine) {
        manualAssociationState[cacheKey][xmlItemId] = Number(selectedLine);
      } else {
        delete manualAssociationState[cacheKey][xmlItemId];
      }
    });
  });

  var saveButton = panel.querySelector('.save-association');
  saveButton.addEventListener('click', function () {
    saveManualAssociations(index, orderData);
  });
  panel.querySelector('.confirm-associations').addEventListener(
    'click',
    function () {
      saveManualAssociations(index, orderData, function () {
        pendingManualOrder = Object.assign({}, orderData, {
          numero: orderData.numero_pedido
        });
        currentAction = 'search_manual';
        showModal('search_manual');
      });
    }
  );
  panel.querySelector('.update-all-items').addEventListener('click', function () {
    pendingManualOrder = Object.assign({}, orderData, {
      numero: orderData.numero_pedido
    });
    currentAction = 'update_all_items';
    showModal('update_all_items');
  });
}

/**
 * Persiste as associações escolhidas no editor.
 *
 * Args:
 *   index: Índice do pedido na listagem.
 *   orderData: Dados do pedido.
 *   onSuccess: Callback executado após persistência bem-sucedida.
 */
function saveManualAssociations(index, orderData, onSuccess) {
  var panel = document.querySelector(
    '[data-association-index="' + index + '"]'
  );
  if (!panel) return;
  var associations = [];
  var incomplete = false;
  panel.querySelectorAll('.manual-association-select').forEach(function (select) {
    if (!select.value) incomplete = true;
    associations.push({
      xml_item_id: Number(select.getAttribute('data-xml-item-id')),
      order_line: Number(select.value)
    });
  });
  if (incomplete) {
    showToast(
      'warning',
      'Associação incompleta',
      'Associe todos os itens da nota antes de salvar.'
    );
    return;
  }

  var buttons = panel.querySelectorAll('button');
  buttons.forEach(function (button) { button.disabled = true; });
  fetch(
    '/api/v1/xml/validacao/' + encodeURIComponent(currentXmlId) +
    '/purchase-orders/' + encodeURIComponent(orderData.numero_pedido) +
    '/item-associations',
    {
      method: 'PUT',
      headers: {
        'Accept': 'application/json',
        'Content-Type': 'application/json'
      },
      credentials: 'same-origin',
      body: JSON.stringify({ associations: associations })
    }
  )
    .then(function (response) {
      return response.json().catch(function () { return null; })
        .then(function (data) {
          if (!response.ok) {
            throw new Error(extractApiError(data, response));
          }
          return data;
        });
    })
    .then(function (data) {
      showToast('success', 'Associações salvas', data.message || 'Vínculos atualizados.');
      if (typeof onSuccess === 'function') onSuccess();
    })
    .catch(function (error) {
      showToast('error', 'Erro', error.message || 'Não foi possível salvar as associações.');
    })
    .finally(function () {
      buttons.forEach(function (button) { button.disabled = false; });
    });
}

function showPreviousOrderPage() {
  if (orderSelectionState.loading || orderSelectionState.page <= 1) return;
  orderSelectionState.page -= 1;
  loadPurchaseOrders(orderSelectionState.cursors[orderSelectionState.page - 1]);
}

function showNextOrderPage() {
  if (orderSelectionState.loading || !orderSelectionState.nextCursor) return;
  var nextCursor = orderSelectionState.nextCursor;
  orderSelectionState.cursors[orderSelectionState.page] = nextCursor;
  orderSelectionState.page += 1;
  loadPurchaseOrders(nextCursor);
}

function retryOrderSelection() {
  if (orderSelectionState.loading) return;
  loadPurchaseOrders(orderSelectionState.cursors[orderSelectionState.page - 1]);
}

// ==========================================
// MODAL E TOAST
// ==========================================

function showModal(action) {
  var overlay = document.getElementById('modalOverlay');
  var header = document.getElementById('modalHeader');
  var title = document.getElementById('modalTitle');
  var message = document.getElementById('modalMessage');
  var details = document.getElementById('modalDetails');
  var confirmBtn = document.getElementById('modalConfirm');

  var config = getModalConfig(action);

  header.className = 'modal-header ' + config.type;
  title.textContent = config.title;
  message.textContent = config.message;
  details.innerHTML = config.details;
  confirmBtn.className = 'modal-btn confirm ' + (config.confirmType || '');
  confirmBtn.innerHTML = config.confirmLabel
    ? '<i class="fas fa-check"></i> ' + escapeHtml(config.confirmLabel)
    : '<i class="fas fa-check"></i> Confirmar';

  overlay.classList.add('active');
}

function hideModal() {
  document.getElementById('modalOverlay').classList.remove('active');
}

function showObservationModal(action) {
  currentAction = action;
  document.getElementById('observationText').value = '';
  document.getElementById('observationModalOverlay').classList.add('active');
}

function hideObservationModal() {
  document.getElementById('observationModalOverlay').classList.remove('active');
}

function showManualOrderModal() {
  document.getElementById('manualOrderNumber').value = '';
  document.getElementById('manualOrderModalOverlay').classList.add('active');
  // Focar no input
  setTimeout(function () {
    document.getElementById('manualOrderNumber').focus();
  }, 100);
}

function hideManualOrderModal() {
  document.getElementById('manualOrderModalOverlay').classList.remove('active');
}

function openXmlEditModal() {
  var xml = currentValidationData && currentValidationData.xml;
  if (!xml) return;
  xmlEditOriginal = xml;
  xmlEditPendingPayload = null;
  var header = document.getElementById('xmlEditHeaderFields');
  var fields = [
    ['numero_nfe', 'Número da NF', xml.numero_nfe || ''],
    ['serie_nfe', 'Série', xml.serie || ''],
    ['data_emissao', 'Data de emissão', (xml.data_emissao || '').slice(0, 16)],
    ['razao_social_emissor', 'Fornecedor', xml.fornecedor || ''],
    ['cnpj_emissor', 'CNPJ do fornecedor', xml.cnpj || ''],
    ['valor_total_nfe', 'Valor total', xml.valor_total || '0']
  ];
  header.innerHTML = fields.map(function (field) {
    return '<label>' + field[1] + '<input data-edit-header="' + field[0] +
      '" type="' + (field[0] === 'data_emissao' ? 'datetime-local' : 'text') +
      '" value="' + escapeHtml(field[2]) + '"></label>';
  }).join('') +
    '<label>Chave de acesso (imutável)<input value="' +
    escapeHtml(xml.chave_nfe || '') + '" readonly></label>';

  document.getElementById('xmlEditItemsBody').innerHTML = (xml.itens || []).map(function (item) {
    return '<tr data-item-id="' + item.id + '">' +
      '<td><input data-field="product_code" value="' + escapeHtml(item.codigo) + '"></td>' +
      '<td><input class="description-input" data-field="product_description" value="' +
      escapeHtml(item.descricao) + '"></td>' +
      '<td><input data-field="quantity" inputmode="decimal" value="' +
      escapeHtml(item.quantidade) + '"></td>' +
      '<td><input data-field="unit" value="' + escapeHtml(item.unidade || '') + '"></td>' +
      '<td><input data-field="unit_price" inputmode="decimal" value="' +
      escapeHtml(item.valorUnitario) + '"></td>' +
      '<td><input data-field="total_price" inputmode="decimal" value="' +
      escapeHtml(item.valorTotal) + '"></td>' +
      '<td><input data-field="codigo_cfop" maxlength="4" value="' +
      escapeHtml(item.cfop || '') + '"></td></tr>';
  }).join('');
  document.getElementById('xmlEditRequestedBy').value =
    document.getElementById('adminRequestedBy').value || '';
  document.getElementById('xmlEditReason').value = '';
  document.getElementById('xmlEditFeedback').textContent = '';
  document.getElementById('xmlEditSave').innerHTML =
    '<i class="fas fa-list-check"></i> Revisar alterações';
  document.getElementById('xmlEditModalOverlay').classList.add('active');
}

function hideXmlEditModal() {
  document.getElementById('xmlEditModalOverlay').classList.remove('active');
  xmlEditPendingPayload = null;
}

function collectXmlEditPayload() {
  var payload = {
    requested_by: document.getElementById('xmlEditRequestedBy').value.trim(),
    reason: document.getElementById('xmlEditReason').value.trim() || null,
    items: []
  };
  document.querySelectorAll('[data-edit-header]').forEach(function (input) {
    payload[input.dataset.editHeader] = input.value.trim();
  });
  document.querySelectorAll('#xmlEditItemsBody tr[data-item-id]').forEach(function (row) {
    var item = { id: Number(row.dataset.itemId) };
    row.querySelectorAll('[data-field]').forEach(function (input) {
      item[input.dataset.field] = input.value.trim();
    });
    payload.items.push(item);
  });
  return payload;
}

function detectXmlChanges(payload) {
  var changes = [];
  var original = xmlEditOriginal;
  var headerMap = {
    numero_nfe: original.numero_nfe,
    serie_nfe: original.serie,
    data_emissao: (original.data_emissao || '').slice(0, 16),
    razao_social_emissor: original.fornecedor,
    cnpj_emissor: original.cnpj,
    valor_total_nfe: String(original.valor_total || '')
  };
  Object.keys(headerMap).forEach(function (field) {
    if (String(headerMap[field] || '') !== String(payload[field] || '')) {
      changes.push(field);
    }
  });
  var originalItems = {};
  (original.itens || []).forEach(function (item) { originalItems[item.id] = item; });
  payload.items.forEach(function (item) {
    var old = originalItems[item.id] || {};
    ['product_code', 'product_description', 'quantity', 'unit',
      'unit_price', 'total_price', 'codigo_cfop'].forEach(function (field) {
      var oldValue = field === 'product_code' ? old.codigo :
        field === 'product_description' ? old.descricao :
        field === 'quantity' ? old.quantidade :
        field === 'unit' ? old.unidade :
        field === 'unit_price' ? old.valorUnitario :
        field === 'total_price' ? old.valorTotal : old.cfop;
      if (String(oldValue || '') !== String(item[field] || '')) {
        changes.push('items.' + item.id + '.' + field);
      }
    });
  });
  return changes;
}

async function submitXmlEdit() {
  var feedback = document.getElementById('xmlEditFeedback');
  var payload = xmlEditPendingPayload || collectXmlEditPayload();
  if (!payload.requested_by || payload.requested_by.length < 3) {
    feedback.textContent = 'Informe o responsável pela alteração.';
    return;
  }
  var changes = detectXmlChanges(payload);
  if (!changes.length) {
    feedback.textContent = 'Nenhum campo foi alterado.';
    return;
  }
  if (!xmlEditPendingPayload) {
    var total = payload.items.reduce(function (sum, item) {
      return sum + Number(item.total_price || 0);
    }, 0);
    if (Math.abs(total - Number(payload.valor_total_nfe)) > 0.01) {
      feedback.textContent = 'A soma dos itens não confere com o valor total da nota.';
      return;
    }
    payload.data_emissao = new Date(payload.data_emissao).toISOString();
    payload.items = payload.items.map(function (item) {
      item.quantity = Number(item.quantity);
      item.unit_price = Number(item.unit_price);
      item.total_price = Number(item.total_price);
      return item;
    });
    xmlEditPendingPayload = payload;
    feedback.innerHTML = 'Alterações identificadas: <strong>' +
      escapeHtml(changes.join(', ')) + '</strong>. Clique novamente para confirmar.';
    document.getElementById('xmlEditSave').innerHTML =
      '<i class="fas fa-check"></i> Confirmar alterações';
    return;
  }

  feedback.textContent = 'Salvando alterações...';
  var response = await AdminToken.fetch(
    '/api/v1/xml/validacao/' + currentXmlId + '/data',
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }
  );
  if (!response) return;
  var result = await response.json().catch(function () { return {}; });
  if (!response.ok) {
    feedback.textContent = result.detail || 'Não foi possível salvar as alterações.';
    xmlEditPendingPayload = null;
    return;
  }
  hideXmlEditModal();
  showToast('success', 'Dados salvos',
    result.message || 'Nova validação agendada.');
  setTimeout(function () { initValidation(currentXmlId); }, 700);
}

function getModalConfig(action) {
  var data = currentValidationData;

  var configs = {
    accept: {
      type: 'success',
      title: 'Confirmar Faturamento',
      message: 'Tem certeza que deseja aceitar e faturar esta nota fiscal?',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Nota Fiscal</span>' +
        '<span class="detail-value">' + (data?.xml?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Pedido ERP</span>' +
        '<span class="detail-value">' + (data?.erp?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Valor Total</span>' +
        '<span class="detail-value">' + formatCurrency(calculateTotal(data?.xml?.itens || [])) + '</span>' +
        '</div>'
    },
    partial_accept: {
      type: 'warning',
      title: 'Aceitar Parcialmente',
      message: 'Deseja aceitar apenas os itens presentes no XML?',
      confirmType: 'warning',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Itens no XML</span>' +
        '<span class="detail-value">' + (data?.xml?.itens?.length || 0) + ' produtos</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Itens no Pedido</span>' +
        '<span class="detail-value">' + (data?.erp?.itens?.length || 0) + ' produtos</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Produtos Faltantes</span>' +
        '<span class="detail-value">' + ((data?.erp?.itens?.length || 0) - (data?.xml?.itens?.length || 0)) + '</span>' +
        '</div>'
    },
    accept_with_diff: {
      type: 'warning',
      title: 'Aceitar com Divergência',
      message: 'Deseja aceitar a nota mesmo com quantidades divergentes?',
      confirmType: 'warning',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Status</span>' +
        '<span class="detail-value">Divergência de Quantidade</span>' +
        '</div>'
    },
    accept_new_values: {
      type: 'warning',
      title: 'Aceitar Novos Valores',
      message: 'Os valores do pedido serão atualizados para os valores do XML. Confirma?',
      confirmType: 'warning',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Total XML</span>' +
        '<span class="detail-value">' + formatCurrency(calculateTotal(data?.xml?.itens || [])) + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Total ERP</span>' +
        '<span class="detail-value">' + formatCurrency(calculateTotal(data?.erp?.itens || [])) + '</span>' +
        '</div>'
    },
    create_order: {
      type: 'info',
      title: 'Criar Novo Pedido',
      message: 'Será criado um novo pedido no ERP com base nos dados do XML. Confirma?',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Nota Fiscal</span>' +
        '<span class="detail-value">' + (data?.xml?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Fornecedor</span>' +
        '<span class="detail-value">' + (data?.xml?.fornecedor || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Itens</span>' +
        '<span class="detail-value">' + (data?.xml?.itens?.length || 0) + ' produtos</span>' +
        '</div>'
    },
    search_manual: {
      type: 'warning',
      title: 'Confirmar Pedido Selecionado',
      message: 'O pedido será validado contra esta nota fiscal antes de continuar o processamento.',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Nota Fiscal</span>' +
        '<span class="detail-value">' + escapeHtml(data?.xml?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Pedido Selecionado</span>' +
        '<span class="detail-value">' + escapeHtml(pendingManualOrder?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Valor do Pedido</span>' +
        '<span class="detail-value">' +
        (pendingManualOrder?.valor_total == null
          ? 'N/A'
          : escapeHtml(formatCurrency(Number(pendingManualOrder.valor_total)))) +
        '</span>' +
        '</div>'
    },
    unlink_order: {
      type: 'warning',
      title: 'Desassociar Pedido',
      message: (
        'O vínculo local será removido e a nota voltará para seleção manual. ' +
        'O pedido não será alterado ou excluído no Sage X3.'
      ),
      confirmType: 'warning',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Nota Fiscal</span>' +
        '<span class="detail-value">' + escapeHtml(data?.xml?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Pedido que será desassociado</span>' +
        '<span class="detail-value">' + escapeHtml(data?.erp?.numero || 'N/A') + '</span>' +
        '</div>'
    },
    update_all_items: {
      type: 'warning',
      title: 'Substituir todos os itens do pedido',
      message: (
        'Você está prestes a substituir todos os itens do pedido ' +
        (pendingManualOrder?.numero || 'selecionado') +
        ' pelos itens desta nota fiscal. As linhas atuais que não fizerem ' +
        'parte da nova composição serão removidas do Sage X3.'
      ),
      confirmType: 'warning',
      confirmLabel: 'Confirmar atualização completa',
      details:
        '<div class="detail-row">' +
        '<span class="detail-label">Pedido</span>' +
        '<span class="detail-value">' + escapeHtml(pendingManualOrder?.numero || 'N/A') + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Itens da nota</span>' +
        '<span class="detail-value">' + (data?.xml?.itens?.length || 0) + '</span>' +
        '</div>' +
        '<div class="detail-row">' +
        '<span class="detail-label">Atenção</span>' +
        '<span class="detail-value">A remoção só ocorre após os novos itens serem confirmados.</span>' +
        '</div>'
    }
  };

  return configs[action] || {
    type: 'info',
    title: 'Confirmar Ação',
    message: 'Deseja prosseguir com esta ação?',
    details: ''
  };
}

function showToast(type, title, message) {
  var container = document.getElementById('toastContainer');
  var id = 'toast_' + Date.now();

  var icons = {
    success: 'fa-check',
    warning: 'fa-exclamation',
    error: 'fa-times',
    info: 'fa-info'
  };

  var toast = document.createElement('div');
  toast.className = 'toast ' + type;
  toast.id = id;
  toast.innerHTML =
    '<div class="toast-icon">' +
    '<i class="fas ' + icons[type] + '"></i>' +
    '</div>' +
    '<div class="toast-content">' +
    '<div class="toast-title">' + title + '</div>' +
    '<div class="toast-message">' + message + '</div>' +
    '</div>' +
    '<button class="toast-close" onclick="closeToast(\'' + id + '\')">' +
    '<i class="fas fa-times"></i>' +
    '</button>';

  container.appendChild(toast);

  // Auto-remove após 5 segundos
  setTimeout(function () { closeToast(id); }, 5000);
}

function closeToast(id) {
  var toast = document.getElementById(id);
  if (toast) {
    toast.style.animation = 'toastSlideIn 0.3s ease reverse';
    setTimeout(function () { toast.remove(); }, 300);
  }
}

// ==========================================
// HANDLERS DE AÇÃO
// ==========================================

function handleActionClick(e) {
  var btn = e.currentTarget;
  var action = btn.getAttribute('data-action');
  var requiresConfirm = btn.getAttribute('data-requires-confirm') === 'true';
  var requiresObservation = btn.getAttribute('data-requires-observation') === 'true';
  var requiresManualOrder = btn.getAttribute('data-requires-manual-order') === 'true';

  currentAction = action;

  if (requiresManualOrder) {
    // Abrir modal para inserir número do pedido manualmente
    showManualOrderModal();
  } else if (requiresObservation) {
    showObservationModal(action);
  } else if (requiresConfirm) {
    showModal(action);
  } else {
    executeAction(action);
  }
}

function mapTipoAcao(action) {
  var map = {
    accept: 'faturamento',
    reject: 'rejeicao',
    pending: 'pendente',
    partial_accept: 'aceite_parcial',
    accept_with_diff: 'aceite_com_divergencia',
    accept_new_values: 'atualizacao_valores',
    create_order: 'criacao_pedido',
    request_review: 'revisao',
    negotiate: 'negociacao',
    search_manual: 'vinculacao_manual',
    unlink_order: 'desassociacao_pedido',
    update_all_items: 'atualizacao_completa'
  };

  return map[action] || 'acao_generica';
}

function executeAction(action, observation) {

  var payload = buildPayload(action, {
    observacao: observation
  });
  var actionButtons = document.querySelectorAll('.action-btn');
  actionButtons.forEach(function (button) { button.disabled = true; });
  // Preparar payload
  // var payload = {
  //   action: action,
  //   xmlId: currentValidationData?.xmlId || null,
  //   validationResult: currentValidationData?.validationResult || null,
  //   observation: observation || null
  // };

  // Mensagens de feedback
  var messages = {
    accept: { title: 'Nota Aceita', msg: 'O faturamento foi iniciado com sucesso.' },
    reject: { title: 'Nota Rejeitada', msg: 'A nota fiscal foi rejeitada.' },
    pending: { title: 'Aguardando', msg: 'O pedido foi colocado em espera.' },
    partial_accept: { title: 'Aceite Parcial', msg: 'Itens disponíveis foram aceitos.' },
    accept_with_diff: { title: 'Aceito com Divergência', msg: 'Nota aceita com ajuste de quantidade.' },
    accept_new_values: { title: 'Valores Atualizados', msg: 'Pedido atualizado com novos valores.' },
    create_order: { title: 'Criação Iniciada', msg: 'A criação do pedido foi iniciada no ERP.' },
    request_review: { title: 'Revisão Solicitada', msg: 'Solicitação de revisão enviada.' },
    negotiate: { title: 'Negociação Solicitada', msg: 'Solicitação de negociação enviada.' },
    search_manual: { title: 'Pedido Vinculado', msg: 'Pedido vinculado manualmente com sucesso.' },
    unlink_order: { title: 'Pedido Desassociado', msg: 'A nota voltou para seleção manual de pedido.' },
    update_all_items: { title: 'Atualização Iniciada', msg: 'A substituição completa dos itens foi iniciada.' }
  };

  sendAction(action, payload)
    .then(function () {
      var msg = messages[action] || { title: 'Ação Executada', msg: 'Operação realizada com sucesso.' };
      var type = action === 'reject' ? 'error' : (action.indexOf('pending') >= 0 || action.indexOf('review') >= 0) ? 'warning' : 'success';

      showToast(type, msg.title, msg.msg);

      // Evento customizado para integrações
      window.dispatchEvent(new CustomEvent('validationAction', { detail: payload }));

      // Callback opcional
      if (typeof window.onValidationAction === 'function') {
        window.onValidationAction(payload);
      }

      if (action === 'unlink_order' || action === 'create_order' || action === 'update_all_items') {
        setTimeout(function () {
          initValidation(currentXmlId);
        }, 600);
      }
    })
    .catch(function (error) {
      console.error('Erro ao executar ação:', error);
      showToast('error', 'Erro', error.message || 'Não foi possível executar a ação.');
    })
    .finally(function () {
      actionButtons.forEach(function (button) { button.disabled = false; });
    });
}

/**
 * Executa a ação de inserir pedido manualmente
 * Envia somente: número da nota fiscal, número do pedido e tipo de ação
 */
function executeManualOrderAction(orderNumber) {
  if (manualLinkInFlight) return;
  manualLinkInFlight = true;

  var selectButtons = document.querySelectorAll('.order-select-btn');
  selectButtons.forEach(function (button) { button.disabled = true; });

  var payload = {
    action: 'search_manual',
    xmlId: Number(currentXmlId),
    numeroNotaFiscal: currentValidationData?.xml?.numero || null,
    numeroPedido: orderNumber,
    tipoAcao: 'vinculacao_manual'
  };

  var baseUrl = typeof API_BASE_URL !== 'undefined' && API_BASE_URL ? API_BASE_URL : '';
  var url = baseUrl + '/api/v1/xml/action';

  fetch(url, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
      'Content-Type': 'application/json'
    },
    credentials: 'same-origin',
    body: JSON.stringify(payload)
  })
    .then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; })
          .then(function (errorData) {
            throw new Error(extractApiError(errorData, response));
          });
      }
      return response.json();
    })
    .then(function (data) {
      showToast('success', 'Pedido Confirmado', data?.message || 'Pedido enviado para validação.');

      // Evento customizado para integrações
      window.dispatchEvent(new CustomEvent('validationAction', { detail: payload }));

      // Callback opcional
      if (typeof window.onValidationAction === 'function') {
        window.onValidationAction(payload);
      }

      pendingManualOrder = null;
      setTimeout(function () {
        initValidation(currentXmlId);
      }, 600);
    })
    .catch(function (error) {
      console.error('Erro ao vincular pedido:', error);
      showToast('error', 'Erro', error.message || 'Não foi possível vincular o pedido.');
      selectButtons.forEach(function (button) { button.disabled = false; });
    })
    .finally(function () {
      manualLinkInFlight = false;
    });
}

function buildPayload(action, extraData) {
  return {
    action: action,
    xmlId: Number(currentXmlId),
    numeroNotaFiscal: currentValidationData?.xml?.numero || null,
    numeroPedido: extraData?.numeroPedido || pendingManualOrder?.numero ||
      currentValidationData?.erp?.numero || null,
    tipoAcao: mapTipoAcao(action),
    observacao: extraData?.observacao || null
  };
}
// ==========================================
// EVENT LISTENERS
// ==========================================

document.addEventListener('DOMContentLoaded', function () {
  var userActionsSection = document.getElementById('userActionsSection');
  var flowSection = document.getElementById('flowSection');
  if (flowSection && userActionsSection && flowSection.parentNode) {
    flowSection.parentNode.insertBefore(userActionsSection, flowSection);
  }
  // Extrair xml_id da URL automaticamente
  var xmlId = getXmlIdFromUrl();

  if (xmlId) {
    initValidation(xmlId);
  } else {
    showError('ID do XML não informado na URL. Use /validacao/123 ou /validacao?xml_id=123');
  }

  // Modal de confirmação
  document.getElementById('modalCancel').addEventListener('click', function () {
    hideModal();
    pendingManualOrder = null;
    pendingAdminFlowAction = null;
  });
  document.getElementById('modalConfirm').addEventListener('click', function () {
    hideModal();
    if (pendingAdminFlowAction) {
      var adminAction = pendingAdminFlowAction;
      pendingAdminFlowAction = null;
      executeAdminFlowRequest(adminAction);
      return;
    }
    if (currentAction === 'search_manual' && pendingManualOrder) {
      executeManualOrderAction(pendingManualOrder.numero);
      return;
    }
    executeAction(currentAction);
  });

  // Modal de observação
  document.getElementById('observationCancel').addEventListener('click', hideObservationModal);
  document.getElementById('observationConfirm').addEventListener('click', function () {
    var observation = document.getElementById('observationText').value.trim();
    if (!observation) {
      showToast('warning', 'Campo Obrigatório', 'Por favor, informe uma observação.');
      return;
    }
    hideObservationModal();
    executeAction(currentAction, observation);
  });

  // Modal de inserir pedido manualmente
  document.getElementById('manualOrderCancel').addEventListener('click', hideManualOrderModal);
  document.getElementById('manualOrderConfirm').addEventListener('click', function () {
    var orderNumber = document.getElementById('manualOrderNumber').value.trim();
    if (!orderNumber) {
      showToast('warning', 'Campo Obrigatório', 'Por favor, informe o número do pedido.');
      return;
    }
    hideManualOrderModal();
    executeManualOrderAction(orderNumber);
  });

  // Permitir confirmar com Enter no input do número do pedido
  document.getElementById('manualOrderNumber').addEventListener('keypress', function (e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      document.getElementById('manualOrderConfirm').click();
    }
  });

  // Fechar modal ao clicar fora
  document.getElementById('modalOverlay').addEventListener('click', function (e) {
    if (e.target === this) {
      hideModal();
      pendingManualOrder = null;
      pendingAdminFlowAction = null;
    }
  });

  document.getElementById('observationModalOverlay').addEventListener('click', function (e) {
    if (e.target === this) hideObservationModal();
  });

  document.getElementById('manualOrderModalOverlay').addEventListener('click', function (e) {
    if (e.target === this) hideManualOrderModal();
  });

  document.getElementById('manageAdminToken').addEventListener('click', function () {
    AdminToken.manage();
  });
  document.getElementById('editXmlData').addEventListener('click', openXmlEditModal);
  document.getElementById('xmlEditCancel').addEventListener('click', hideXmlEditModal);
  document.getElementById('xmlEditSave').addEventListener('click', submitXmlEdit);
  document.getElementById('xmlEditModalOverlay').addEventListener('click', function (e) {
    if (e.target === this) hideXmlEditModal();
  });
  document.getElementById('yitfCorrectionCancel').addEventListener(
    'click',
    hideYitfCorrection
  );
  document.getElementById('yitfCorrectionSave').addEventListener(
    'click',
    saveYitfCorrection
  );
  document.getElementById('yitfCorrectionModalOverlay').addEventListener(
    'click',
    function (e) {
      if (e.target === this) hideYitfCorrection();
    }
  );

  document.getElementById('orderSelectionPrev').addEventListener('click', showPreviousOrderPage);
  document.getElementById('orderSelectionNext').addEventListener('click', showNextOrderPage);
  document.getElementById('orderSelectionRetry').addEventListener('click', retryOrderSelection);
});

// ==========================================
// API PÚBLICA
// ==========================================

// Expor funções para uso externo
window.initValidation = initValidation;
window.loadValidationData = loadValidationData;
window.retryLoad = retryLoad;
window.goBack = goBack;
window.closeToast = closeToast;
