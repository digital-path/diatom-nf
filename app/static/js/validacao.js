// ==========================================
// VALIDACAO XML x ERP - PRODUCAO
// ==========================================

// Estado da aplicacao
let currentValidationData = null;
let currentAction = null;
let currentXmlId = null;

// ==========================================
// FUNCOES AUXILIARES
// ==========================================

/**
 * Extrai o xml_id da URL
 * Suporta formatos: /validacao/123 ou /validacao?xml_id=123
 */
function getXmlIdFromUrl() {
  // Tentar pegar da URL path: /validacao/123
  const pathMatch = window.location.pathname.match(/\/validacao\/(\d+)/);
  if (pathMatch) {
    return pathMatch[1];
  }
  
  // Tentar pegar da query string: ?xml_id=123
  const urlParams = new URLSearchParams(window.location.search);
  const xmlId = urlParams.get('xml_id') || urlParams.get('id');
  if (xmlId) {
    return xmlId;
  }
  
  return null;
}

function formatCurrency(value) {
  return value.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function calculateTotal(items) {
  if (!items || !Array.isArray(items)) return 0;
  return items.reduce((acc, item) => acc + (item.quantidade * item.valorUnitario), 0);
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
  document.getElementById('errorMessage').textContent = message || 'Ocorreu um erro ao carregar os dados de validacao.';
  hideAllContentSections();
}

function showContent() {
  document.getElementById('loadingSection').classList.add('hidden');
  document.getElementById('errorSection').classList.add('hidden');
  
  // Mostrar secoes de conteudo
  document.querySelectorAll('.content-section').forEach(section => {
    section.classList.add('visible');
  });
}

function hideAllContentSections() {
  document.querySelectorAll('.content-section').forEach(section => {
    section.classList.remove('visible');
  });
}

// ==========================================
// FETCH DE DADOS
// ==========================================

async function fetchValidationData(xmlId) {
  // Usar a mesma origem da pagina
  const url = `/api/v1/xml/validacao/${xmlId}`;
  
  const response = await fetch(url, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
      'Content-Type': 'application/json'
    },
    credentials: 'same-origin'
  });
  
  if (!response.ok) {
    const errorData = await response.json().catch(() => null);
    throw new Error(errorData?.message || `Erro ${response.status}: ${response.statusText}`);
  }
  
  return response.json();
}

async function sendAction(action, payload) {
  const baseUrl = typeof API_BASE_URL !== 'undefined' && API_BASE_URL ? API_BASE_URL : '';
  const url = `${baseUrl}/api/validacao/action`;
  
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
      'Content-Type': 'application/json'
    },
    credentials: 'same-origin',
    body: JSON.stringify(payload)
  });
  
  if (!response.ok) {
    const errorData = await response.json().catch(() => null);
    throw new Error(errorData?.message || `Erro ${response.status}: ${response.statusText}`);
  }
  
  return response.json();
}

// ==========================================
// INICIALIZACAO
// ==========================================

async function initValidation(xmlId) {
  if (!xmlId) {
    showError('ID do XML nao informado.');
    return;
  }
  
  // Guardar o xml_id atual
  currentXmlId = xmlId;
  
  showLoading();
  
  try {
    const data = await fetchValidationData(xmlId);
    loadValidationData(data);
  } catch (error) {
    console.error('Erro ao carregar dados:', error);
    showError(error.message);
  }
}

function retryLoad() {
  const xmlId = currentXmlId || getXmlIdFromUrl();
  initValidation(xmlId);
}

// ==========================================
// FUNCOES DE RENDERIZACAO
// ==========================================

function renderXmlData(xml) {
  const container = document.getElementById('xmlData');
  
  container.innerHTML = `
    <div class="info-grid">
      <div class="info-item">
        <span class="info-label">Numero NF</span>
        <span class="info-value highlight">${xml.numero || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Serie</span>
        <span class="info-value">${xml.serie || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Data Emissao</span>
        <span class="info-value">${xml.dataEmissao || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Pedido Referencia</span>
        <span class="info-value highlight">${xml.pedidoRef || 'N/A'}</span>
      </div>
      <div class="info-item full-width">
        <span class="info-label">Fornecedor</span>
        <span class="info-value">${xml.fornecedor || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">CNPJ</span>
        <span class="info-value">${xml.cnpj || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Total Itens</span>
        <span class="info-value">${xml.itens?.length || 0} produto(s)</span>
      </div>
    </div>
  `;
}

function renderErpData(erp, found) {
  const container = document.getElementById('erpData');
  const card = document.getElementById('erpCard');
  
  if (!found || !erp) {
    card.classList.add('not-found');
    container.innerHTML = `
      <div class="not-found-icon">
        <i class="fas fa-search"></i>
      </div>
      <p class="not-found-text">Pedido nao encontrado no ERP</p>
    `;
    return;
  }
  
  card.classList.remove('not-found');
  
  container.innerHTML = `
    <div class="info-grid">
      <div class="info-item">
        <span class="info-label">Numero Pedido</span>
        <span class="info-value highlight">${erp.numero || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Data Criacao</span>
        <span class="info-value">${erp.dataCriacao || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Status</span>
        <span class="info-value">${erp.status || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Vendedor</span>
        <span class="info-value">${erp.vendedor || 'N/A'}</span>
      </div>
      <div class="info-item full-width">
        <span class="info-label">Cliente</span>
        <span class="info-value">${erp.cliente || 'N/A'}</span>
      </div>
      <div class="info-item">
        <span class="info-label">Total Itens</span>
        <span class="info-value">${erp.itens?.length || 0} produto(s)</span>
      </div>
    </div>
  `;
}

function renderComparison(xml, erp, found) {
  const section = document.getElementById('comparisonSection');
  const body = document.getElementById('comparisonBody');
  
  if (!found || !erp) {
    section.classList.add('hidden');
    section.classList.remove('visible');
    return;
  }
  
  section.classList.remove('hidden');
  
  // Criar mapa de itens do ERP
  const erpMap = {};
  (erp.itens || []).forEach(item => {
    erpMap[item.codigo] = item;
  });
  
  // Criar mapa de itens do XML
  const xmlMap = {};
  (xml.itens || []).forEach(item => {
    xmlMap[item.codigo] = item;
  });
  
  // Todos os codigos unicos
  const allCodes = [...new Set([...Object.keys(xmlMap), ...Object.keys(erpMap)])];
  
  let html = '';
  
  allCodes.forEach(codigo => {
    const xmlItem = xmlMap[codigo];
    const erpItem = erpMap[codigo];
    
    let status, rowClass, observation;
    let qtyXmlClass = '', qtyErpClass = '', valXmlClass = '', valErpClass = '';
    
    if (!xmlItem && erpItem) {
      status = '<span class="status-badge missing"><i class="fas fa-times"></i> Ausente</span>';
      rowClass = 'row-missing';
      observation = 'Produto nao consta no XML';
    } else if (xmlItem && !erpItem) {
      status = '<span class="status-badge warning"><i class="fas fa-plus"></i> Extra</span>';
      rowClass = 'row-warning';
      observation = 'Produto nao consta no pedido';
    } else if (xmlItem.quantidade !== erpItem.quantidade) {
      status = '<span class="status-badge warning"><i class="fas fa-exclamation"></i> Divergente</span>';
      rowClass = 'row-warning';
      observation = `Diferenca de ${Math.abs(xmlItem.quantidade - erpItem.quantidade)} unidade(s)`;
      qtyXmlClass = 'cell-highlight warning';
      qtyErpClass = 'cell-highlight warning';
    } else if (xmlItem.valorUnitario !== erpItem.valorUnitario) {
      status = '<span class="status-badge error"><i class="fas fa-dollar-sign"></i> Valor</span>';
      rowClass = 'row-error';
      const diff = xmlItem.valorUnitario - erpItem.valorUnitario;
      observation = `Diferenca de ${formatCurrency(Math.abs(diff))}`;
      valXmlClass = 'cell-highlight error';
      valErpClass = 'cell-highlight error';
    } else {
      status = '<span class="status-badge ok"><i class="fas fa-check"></i> OK</span>';
      rowClass = 'row-ok';
      observation = '—';
    }
    
    html += `
      <tr class="${rowClass}">
        <td>${status}</td>
        <td>${codigo}</td>
        <td>${xmlItem ? xmlItem.descricao : erpItem.descricao}</td>
        <td class="${qtyXmlClass}">${xmlItem ? xmlItem.quantidade : '—'}</td>
        <td class="${qtyErpClass}">${erpItem ? erpItem.quantidade : '—'}</td>
        <td class="${valXmlClass}">${xmlItem ? formatCurrency(xmlItem.valorUnitario) : '—'}</td>
        <td class="${valErpClass}">${erpItem ? formatCurrency(erpItem.valorUnitario) : '—'}</td>
        <td>${observation}</td>
      </tr>
    `;
  });
  
  body.innerHTML = html;
}

function renderTotals(xml, erp, found) {
  const totalXmlEl = document.getElementById('totalXml');
  const totalErpEl = document.getElementById('totalErp');
  const totalDiffEl = document.getElementById('totalDiff');
  const diffCard = document.getElementById('diffCard');
  
  const totalXml = calculateTotal(xml.itens);
  totalXmlEl.textContent = formatCurrency(totalXml);
  
  if (!found || !erp) {
    totalErpEl.textContent = '—';
    totalDiffEl.textContent = '—';
    diffCard.className = 'total-card diff-total';
    return;
  }
  
  const totalErp = calculateTotal(erp.itens);
  totalErpEl.textContent = formatCurrency(totalErp);
  
  const diff = totalXml - totalErp;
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

function renderStatus(validationResult) {
  const container = document.getElementById('statusSection');
  
  let icon, title, description, bannerClass;
  
  switch (validationResult.type) {
    case 'success':
      icon = 'fa-check-circle';
      title = 'Validacao Concluida com Sucesso';
      description = 'Todos os dados do XML conferem com o pedido do ERP. O sistema esta pronto para criar a encomenda e faturar.';
      bannerClass = 'success';
      break;
    case 'missing_products':
      icon = 'fa-box-open';
      title = 'Produtos Faltando';
      description = `Foram identificados ${validationResult.count} produto(s) do pedido que nao constam no XML entregue.`;
      bannerClass = 'error';
      break;
    case 'quantity_diff':
      icon = 'fa-hashtag';
      title = 'Quantidade Divergente';
      description = `A quantidade de ${validationResult.count} item(ns) esta diferente entre o XML e o pedido.`;
      bannerClass = 'warning';
      break;
    case 'value_diff':
      icon = 'fa-dollar-sign';
      title = 'Valores Divergentes';
      description = 'Os valores unitarios de alguns produtos estao diferentes entre o XML e o pedido.';
      bannerClass = 'error';
      break;
    case 'not_found':
      icon = 'fa-search';
      title = 'Pedido Nao Encontrado';
      description = 'O pedido referenciado no XML nao foi localizado no sistema ERP.';
      bannerClass = 'info';
      break;
    default:
      icon = 'fa-question-circle';
      title = 'Status Desconhecido';
      description = 'Nao foi possivel determinar o status da validacao.';
      bannerClass = 'info';
  }
  
  container.innerHTML = `
    <div class="status-banner ${bannerClass} fade-in">
      <div class="status-icon">
        <i class="fas ${icon}"></i>
      </div>
      <div class="status-content">
        <div class="status-title">${title}</div>
        <div class="status-description">${description}</div>
      </div>
    </div>
  `;
}

function renderAction(validationResult) {
  const container = document.getElementById('actionSection');
  
  let steps, alertHtml = '';
  
  switch (validationResult.type) {
    case 'success':
      steps = [
        { title: 'Criar Encomenda', description: 'O sistema criara a encomenda com base nos dados validados.' },
        { title: 'Faturar XML', description: 'A nota fiscal sera processada e vinculada ao pedido.' },
        { title: 'Atualizar Status', description: 'O pedido sera marcado como faturado no ERP.' }
      ];
      break;
    case 'missing_products':
      steps = [
        { title: 'Aguardar Acao Manual', description: 'O sistema aguardara intervencao do usuario.' },
        { title: 'Verificar Entrega', description: 'Confirme se os produtos faltantes serao entregues posteriormente.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atencao:</strong> O faturamento nao pode ser concluido automaticamente. Verifique com o fornecedor sobre os produtos faltantes antes de prosseguir.</p>
        </div>
      `;
      break;
    case 'quantity_diff':
      steps = [
        { title: 'Revisar Quantidades', description: 'Verifique se as quantidades entregues estao corretas.' },
        { title: 'Ajustar Pedido', description: 'Atualize o pedido no ERP se necessario.' },
        { title: 'Reprocessar', description: 'Execute nova validacao apos os ajustes.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atencao:</strong> As quantidades divergentes podem indicar entrega parcial ou erro no documento fiscal.</p>
        </div>
      `;
      break;
    case 'value_diff':
      steps = [
        { title: 'Verificar Negociacao', description: 'Confirme os valores acordados com o fornecedor.' },
        { title: 'Atualizar Precos', description: 'Ajuste os valores no pedido do ERP se necessario.' },
        { title: 'Revalidar', description: 'Execute nova validacao apos os ajustes.' }
      ];
      alertHtml = `
        <div class="action-warning">
          <i class="fas fa-exclamation-triangle"></i>
          <p><strong>Atencao:</strong> Divergencias de valor podem impactar o financeiro. Verifique antes de prosseguir com o faturamento.</p>
        </div>
      `;
      break;
    case 'not_found':
      steps = [
        { title: 'Criar Novo Pedido', description: 'O sistema criara automaticamente um novo pedido no ERP.' },
        { title: 'Vincular XML', description: 'A nota fiscal sera associada ao novo pedido.' },
        { title: 'Seguir Fluxo Normal', description: 'O processo continuara normalmente apos a criacao.' }
      ];
      alertHtml = `
        <div class="action-info">
          <i class="fas fa-info-circle"></i>
          <p><strong>Informacao:</strong> Um novo pedido sera criado automaticamente com os dados do XML. Certifique-se de revisar os dados do novo pedido.</p>
        </div>
      `;
      break;
    default:
      steps = [
        { title: 'Aguardar', description: 'Aguarde instrucoes adicionais.' }
      ];
  }
  
  const stepsHtml = steps.map((step, index) => `
    <div class="action-step">
      <div class="step-number">${index + 1}</div>
      <div class="step-content">
        <div class="step-title">${step.title}</div>
        <div class="step-description">${step.description}</div>
      </div>
    </div>
  `).join('');
  
  container.innerHTML = `
    <div class="action-card fade-in">
      <div class="action-header">
        <i class="fas fa-bolt"></i>
        <h2>Proximas Acoes do Sistema</h2>
      </div>
      <div class="action-body">
        <div class="action-steps">
          ${stepsHtml}
        </div>
        ${alertHtml}
      </div>
    </div>
  `;
}

function renderUserActions(validationResult) {
  const container = document.getElementById('userActionsButtons');
  let buttonsHtml = '';
  
  switch (validationResult.type) {
    case 'success':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept" data-requires-confirm="true">
          <i class="fas fa-check-circle"></i>
          Aceitar e Faturar
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'missing_products':
      buttonsHtml = `
        <button class="action-btn partial" data-action="partial_accept" data-requires-confirm="true">
          <i class="fas fa-check-double"></i>
          Aceitar Parcialmente
        </button>
        <button class="action-btn pending" data-action="pending" data-requires-observation="true">
          <i class="fas fa-clock"></i>
          Aguardar Entrega
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar XML
        </button>
      `;
      break;
    
    case 'quantity_diff':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept_with_diff" data-requires-confirm="true">
          <i class="fas fa-check"></i>
          Aceitar com Divergencia
        </button>
        <button class="action-btn review" data-action="request_review" data-requires-observation="true">
          <i class="fas fa-search"></i>
          Solicitar Revisao
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'value_diff':
      buttonsHtml = `
        <button class="action-btn accept" data-action="accept_new_values" data-requires-confirm="true">
          <i class="fas fa-dollar-sign"></i>
          Aceitar Novos Valores
        </button>
        <button class="action-btn review" data-action="negotiate" data-requires-observation="true">
          <i class="fas fa-handshake"></i>
          Solicitar Negociacao
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
      break;
    
    case 'not_found':
      buttonsHtml = `
        <button class="action-btn create" data-action="create_order" data-requires-confirm="true">
          <i class="fas fa-plus-circle"></i>
          Criar Novo Pedido
        </button>
        <button class="action-btn review" data-action="search_manual" data-requires-observation="true">
          <i class="fas fa-search"></i>
          Buscar Manualmente
        </button>
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar XML
        </button>
      `;
      break;
    
    default:
      buttonsHtml = `
        <button class="action-btn reject" data-action="reject" data-requires-observation="true">
          <i class="fas fa-times-circle"></i>
          Rejeitar
        </button>
      `;
  }
  
  container.innerHTML = buttonsHtml;
  
  // Adicionar event listeners aos botoes
  container.querySelectorAll('.action-btn').forEach(btn => {
    btn.addEventListener('click', handleActionClick);
  });
}

// ==========================================
// LOGICA DE VALIDACAO
// ==========================================

function validateData(xml, erp, found) {
  if (!found || !erp) {
    return { type: 'not_found' };
  }
  
  // Criar mapas
  const erpMap = {};
  (erp.itens || []).forEach(item => {
    erpMap[item.codigo] = item;
  });
  
  const xmlMap = {};
  (xml.itens || []).forEach(item => {
    xmlMap[item.codigo] = item;
  });
  
  // Verificar produtos faltando (estao no ERP mas nao no XML)
  const missingProducts = (erp.itens || []).filter(item => !xmlMap[item.codigo]);
  if (missingProducts.length > 0) {
    return { type: 'missing_products', count: missingProducts.length };
  }
  
  // Verificar valores diferentes
  let hasValueDiff = false;
  for (const item of (xml.itens || [])) {
    const erpItem = erpMap[item.codigo];
    if (erpItem && item.valorUnitario !== erpItem.valorUnitario) {
      hasValueDiff = true;
      break;
    }
  }
  if (hasValueDiff) {
    return { type: 'value_diff' };
  }
  
  // Verificar quantidades diferentes
  let quantityDiffCount = 0;
  for (const item of (xml.itens || [])) {
    const erpItem = erpMap[item.codigo];
    if (erpItem && item.quantidade !== erpItem.quantidade) {
      quantityDiffCount++;
    }
  }
  if (quantityDiffCount > 0) {
    return { type: 'quantity_diff', count: quantityDiffCount };
  }
  
  // Tudo certo
  return { type: 'success' };
}

// ==========================================
// CARREGAMENTO DE DADOS
// ==========================================

function loadValidationData(data) {
  // Renderizar dados do XML
  renderXmlData(data.xml);
  
  // Renderizar dados do ERP
  renderErpData(data.erp, data.found);
  
  // Validar dados (se o backend nao enviar validationResult)
  const validationResult = data.validationResult || validateData(data.xml, data.erp, data.found);
  
  // Armazenar para uso nos botoes
  currentValidationData = {
    xmlId: currentXmlId,
    xml: data.xml,
    erp: data.erp,
    found: data.found,
    validationResult: validationResult
  };
  
  // Renderizar componentes
  renderStatus(validationResult);
  renderComparison(data.xml, data.erp, data.found);
  renderTotals(data.xml, data.erp, data.found);
  renderAction(validationResult);
  renderUserActions(validationResult);
  
  // Mostrar conteudo
  showContent();
}

// ==========================================
// MODAL E TOAST
// ==========================================

function showModal(action) {
  const overlay = document.getElementById('modalOverlay');
  const header = document.getElementById('modalHeader');
  const title = document.getElementById('modalTitle');
  const message = document.getElementById('modalMessage');
  const details = document.getElementById('modalDetails');
  const confirmBtn = document.getElementById('modalConfirm');
  
  const config = getModalConfig(action);
  
  header.className = `modal-header ${config.type}`;
  title.textContent = config.title;
  message.textContent = config.message;
  details.innerHTML = config.details;
  confirmBtn.className = `modal-btn confirm ${config.confirmType || ''}`;
  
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

function getModalConfig(action) {
  const data = currentValidationData;
  
  const configs = {
    accept: {
      type: 'success',
      title: 'Confirmar Faturamento',
      message: 'Tem certeza que deseja aceitar e faturar esta nota fiscal?',
      details: `
        <div class="detail-row">
          <span class="detail-label">Nota Fiscal</span>
          <span class="detail-value">${data?.xml?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Pedido ERP</span>
          <span class="detail-value">${data?.erp?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Valor Total</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.xml?.itens || []))}</span>
        </div>
      `
    },
    partial_accept: {
      type: 'warning',
      title: 'Aceitar Parcialmente',
      message: 'Deseja aceitar apenas os itens presentes no XML?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Itens no XML</span>
          <span class="detail-value">${data?.xml?.itens?.length || 0} produtos</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Itens no Pedido</span>
          <span class="detail-value">${data?.erp?.itens?.length || 0} produtos</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Produtos Faltantes</span>
          <span class="detail-value">${(data?.erp?.itens?.length || 0) - (data?.xml?.itens?.length || 0)}</span>
        </div>
      `
    },
    accept_with_diff: {
      type: 'warning',
      title: 'Aceitar com Divergencia',
      message: 'Deseja aceitar a nota mesmo com quantidades divergentes?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Status</span>
          <span class="detail-value">Divergencia de Quantidade</span>
        </div>
      `
    },
    accept_new_values: {
      type: 'warning',
      title: 'Aceitar Novos Valores',
      message: 'Os valores do pedido serao atualizados para os valores do XML. Confirma?',
      confirmType: 'warning',
      details: `
        <div class="detail-row">
          <span class="detail-label">Total XML</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.xml?.itens || []))}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Total ERP</span>
          <span class="detail-value">${formatCurrency(calculateTotal(data?.erp?.itens || []))}</span>
        </div>
      `
    },
    create_order: {
      type: 'info',
      title: 'Criar Novo Pedido',
      message: 'Sera criado um novo pedido no ERP com base nos dados do XML. Confirma?',
      details: `
        <div class="detail-row">
          <span class="detail-label">Nota Fiscal</span>
          <span class="detail-value">${data?.xml?.numero || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Fornecedor</span>
          <span class="detail-value">${data?.xml?.fornecedor || 'N/A'}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label">Itens</span>
          <span class="detail-value">${data?.xml?.itens?.length || 0} produtos</span>
        </div>
      `
    }
  };
  
  return configs[action] || {
    type: 'info',
    title: 'Confirmar Acao',
    message: 'Deseja prosseguir com esta acao?',
    details: ''
  };
}

function showToast(type, title, message) {
  const container = document.getElementById('toastContainer');
  const id = 'toast_' + Date.now();
  
  const icons = {
    success: 'fa-check',
    warning: 'fa-exclamation',
    error: 'fa-times',
    info: 'fa-info'
  };
  
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.id = id;
  toast.innerHTML = `
    <div class="toast-icon">
      <i class="fas ${icons[type]}"></i>
    </div>
    <div class="toast-content">
      <div class="toast-title">${title}</div>
      <div class="toast-message">${message}</div>
    </div>
    <button class="toast-close" onclick="closeToast('${id}')">
      <i class="fas fa-times"></i>
    </button>
  `;
  
  container.appendChild(toast);
  
  // Auto-remove apos 5 segundos
  setTimeout(() => closeToast(id), 5000);
}

function closeToast(id) {
  const toast = document.getElementById(id);
  if (toast) {
    toast.style.animation = 'toastSlideIn 0.3s ease reverse';
    setTimeout(() => toast.remove(), 300);
  }
}

// ==========================================
// HANDLERS DE ACAO
// ==========================================

function handleActionClick(e) {
  const btn = e.currentTarget;
  const action = btn.getAttribute('data-action');
  const requiresConfirm = btn.getAttribute('data-requires-confirm') === 'true';
  const requiresObservation = btn.getAttribute('data-requires-observation') === 'true';
  
  currentAction = action;
  
  if (requiresObservation) {
    showObservationModal(action);
  } else if (requiresConfirm) {
    showModal(action);
  } else {
    executeAction(action);
  }
}

async function executeAction(action, observation = null) {
  // Preparar payload
  const payload = {
    action: action,
    xmlId: currentValidationData?.xmlId || null,
    timestamp: new Date().toISOString(),
    xml: currentValidationData?.xml || null,
    erp: currentValidationData?.erp || null,
    validationResult: currentValidationData?.validationResult || null,
    observation: observation
  };
  
  // Mensagens de feedback
  const messages = {
    accept: { title: 'Nota Aceita', msg: 'O faturamento foi iniciado com sucesso.' },
    reject: { title: 'Nota Rejeitada', msg: 'A nota fiscal foi rejeitada.' },
    pending: { title: 'Aguardando', msg: 'O pedido foi colocado em espera.' },
    partial_accept: { title: 'Aceite Parcial', msg: 'Itens disponiveis foram aceitos.' },
    accept_with_diff: { title: 'Aceito com Divergencia', msg: 'Nota aceita com ajuste de quantidade.' },
    accept_new_values: { title: 'Valores Atualizados', msg: 'Pedido atualizado com novos valores.' },
    create_order: { title: 'Pedido Criado', msg: 'Novo pedido criado no ERP.' },
    request_review: { title: 'Revisao Solicitada', msg: 'Solicitacao de revisao enviada.' },
    negotiate: { title: 'Negociacao Solicitada', msg: 'Solicitacao de negociacao enviada.' },
    search_manual: { title: 'Busca Manual', msg: 'Tarefa de busca criada.' }
  };
  
  try {
    // Enviar para o backend
    await sendAction(action, payload);
    
    const msg = messages[action] || { title: 'Acao Executada', msg: 'Operacao realizada com sucesso.' };
    const type = action === 'reject' ? 'error' : action.includes('pending') || action.includes('review') ? 'warning' : 'success';
    
    showToast(type, msg.title, msg.msg);
    
    // Evento customizado para integracoes
    window.dispatchEvent(new CustomEvent('validationAction', { detail: payload }));
    
    // Callback opcional
    if (typeof window.onValidationAction === 'function') {
      window.onValidationAction(payload);
    }
    
  } catch (error) {
    console.error('Erro ao executar acao:', error);
    showToast('error', 'Erro', error.message || 'Nao foi possivel executar a acao.');
  }
}

// ==========================================
// EVENT LISTENERS
// ==========================================

document.addEventListener('DOMContentLoaded', function() {
  // Extrair xml_id da URL automaticamente
  const xmlId = getXmlIdFromUrl();
  
  if (xmlId) {
    initValidation(xmlId);
  } else {
    showError('ID do XML nao informado na URL. Use /validacao/123 ou /validacao?xml_id=123');
  }
  
  // Modal de confirmacao
  document.getElementById('modalCancel').addEventListener('click', hideModal);
  document.getElementById('modalConfirm').addEventListener('click', function() {
    hideModal();
    executeAction(currentAction);
  });
  
  // Modal de observacao
  document.getElementById('observationCancel').addEventListener('click', hideObservationModal);
  document.getElementById('observationConfirm').addEventListener('click', function() {
    const observation = document.getElementById('observationText').value.trim();
    if (!observation) {
      showToast('warning', 'Campo Obrigatorio', 'Por favor, informe uma observacao.');
      return;
    }
    hideObservationModal();
    executeAction(currentAction, observation);
  });
  
  // Fechar modal ao clicar fora
  document.getElementById('modalOverlay').addEventListener('click', function(e) {
    if (e.target === this) hideModal();
  });
  
  document.getElementById('observationModalOverlay').addEventListener('click', function(e) {
    if (e.target === this) hideObservationModal();
  });
});

// ==========================================
// API PUBLICA
// ==========================================

// Expor funcoes para uso externo
window.initValidation = initValidation;
window.loadValidationData = loadValidationData;
window.retryLoad = retryLoad;
