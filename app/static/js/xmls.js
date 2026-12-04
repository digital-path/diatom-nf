// ==========================================
// DADOS MOCK - SIMULAÇÃO DE XMLs
// ==========================================

let xmlsData = [];

// ==========================================
// VARIÁVEIS GLOBAIS
// ==========================================

let currentPage = 1;
let itemsPerPage = 10;
let filteredData = [];
let refreshTimer = null;
let previousStatuses = {};
let dashboardFilter = 'total';

// ==========================================
// FUNÇÕES UTILITÁRIAS
// ==========================================

function formatCurrency(value) {
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL'
  }).format(value);
}

async function fetchXmls() {
  try {
    const response = await fetch('/api/v1/xml/list', {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json'
      }
    });

    if (!response.ok) {
      throw new Error(`Erro ao buscar XMLs: ${response.status}`);
    }

    const data = await response.json();

    xmlsData = data.data.map(xml => ({
      id: xml.id,
      numero: xml.numero,
      serie: xml.serie,
      chave: xml.chave,
      pedidoErp: xml.pedido_erp,
      pedidoEncontrado: xml.pedido_encontrado,
      pedidoStatus: xml.pedido_status,
      pedidoStatusLabel: xml.pedido_status_label,
      pedidoCriado: xml.pedido_criado,
      tipoAssociacao: xml.tipo_associacao,
      estabelecimento: xml.estabelecimento,
      yitfPendingItems: xml.yitf_pending_items || 0,
      fornecedor: xml.fornecedor,
      cnpj: xml.cnpj,
      valorTotal: xml.valor_total,
      dataRecebimento: xml.data_recebimento,
      status: xml.status
      ,
      statusInterno: xml.status_interno,
      processingStage: xml.processing_stage,
      processingDescription: xml.processing_description,
      processingError: xml.processing_error,
      outboxStatus: xml.outbox_status,
      outboxEventType: xml.outbox_event_type,
      retryAt: xml.retry_at,
      isActive: xml.is_active === true,
      updatedAt: xml.updated_at
    }));

    filteredData = [...xmlsData];
    const preservedPage = currentPage;
    applyFilters();
    currentPage = Math.min(
      preservedPage,
      Math.max(1, Math.ceil(filteredData.length / itemsPerPage))
    );
    renderTable();
    renderPagination();
    previousStatuses = Object.fromEntries(
      xmlsData.map(xml => [xml.id, `${xml.statusInterno}:${xml.outboxStatus}`])
    );
    document.getElementById('backgroundUpdated').textContent =
      'Atualizado às ' + new Date().toLocaleTimeString('pt-BR');
  } catch (error) {
    console.error(error);

    filteredData = [];
    updateSummary();
    renderTable();
    renderPagination();
  } finally {
    scheduleRefresh();
  }
}

function formatDate(dateString) {
  const date = new Date(dateString);
  return new Intl.DateTimeFormat('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  }).format(date);
}

function formatChave(chave) {
  // Mostrar início e fim da chave
  if (chave.length > 20) {
    return chave.substring(0, 10) + '...' + chave.substring(chave.length - 10);
  }
  return chave;
}

function getStatusConfig(status) {
  const configs = {
    processando: {
      label: 'Em processamento',
      icon: 'fa-spinner fa-spin'
    },

    processing: {
      label: 'Processando',
      icon: 'fa-spinner fa-spin'
    },

    pendente_avaliacao: {
      label: 'Aguardando ação humana',
      icon: 'fa-user-clock'
    },

    validated: {
      label: 'Validado',
      icon: 'fa-check-circle'
    },

    rejeitado: {
      label: 'Divergente',
      icon: 'fa-exclamation-triangle'
    },

    rejected: {
      label: 'Rejeitado',
      icon: 'fa-times-circle'
    },

    finalizado: {
      label: 'Finalizado',
      icon: 'fa-check-circle'
    },

    completed: {
      label: 'Completo',
      icon: 'fa-check-double'
    },
    pendente_avaliacao: {
      label: 'Pendente de Avaliação',
      icon: 'fa-question-circle'
    },

    erro: {
      label: 'Erro',
      icon: 'fa-bug'
    }
  };
  return configs[status] || { label: status, icon: 'fa-question-circle' };
}

function getStatusPrincipalConfig(xml) {
  if (xml.processingStage) {
    return {
      label: xml.processingStage,
      icon: xml.isActive ? 'fa-spinner fa-spin' : 'fa-circle-info',
      class: xml.isActive ? 'pesquisando' : (xml.status || 'pendente')
    };
  }
  const configs = {
    aguardando_pesquisa: { icon: 'fa-hourglass-half', class: 'aguardando_pesquisa' },
    pesquisando: { icon: 'fa-spinner fa-spin', class: 'pesquisando' },
    nao_encontrado: { icon: 'fa-search-minus', class: 'nao_encontrado' },
    selecao_manual: { icon: 'fa-hand-pointer', class: 'selecao_manual' },
    encontrado: { icon: 'fa-search', class: 'encontrado' }
  };
  const visual = configs[xml.pedidoStatus] || configs.aguardando_pesquisa;
  return {
    label: xml.pedidoStatusLabel || 'Aguardando pesquisa',
    icon: visual.icon,
    class: visual.class
  };
}

// ==========================================
// RENDERIZAÇÃO DA TABELA
// ==========================================

function renderTable() {
  const tbody = document.getElementById('xmlTableBody');
  const cardsContainer = document.getElementById('xmlCardsContainer');
  const emptyState = document.getElementById('emptyState');
  const tableContainer = document.querySelector('.table-container');

  const start = (currentPage - 1) * itemsPerPage;
  const end = start + itemsPerPage;
  const pageData = filteredData.slice(start, end);

  if (pageData.length === 0) {
    tbody.innerHTML = '';
    cardsContainer.innerHTML = '';
    emptyState.classList.remove('hidden');
    tableContainer.classList.add('hidden');
    return;
  }

  emptyState.classList.add('hidden');
  tableContainer.classList.remove('hidden');

  // Renderizar tabela desktop
  tbody.innerHTML = pageData.map(xml => {
    const statusConfig = getStatusConfig(xml.status);
    const statusPrincipal = getStatusPrincipalConfig(xml);
    const orderStatusClass = `pedido-status-${xml.pedidoStatus || 'aguardando_pesquisa'}`;
    const orderLabel = xml.pedidoErp || xml.pedidoStatusLabel || 'Aguardando pesquisa';
    const changed = previousStatuses[xml.id] &&
      previousStatuses[xml.id] !== `${xml.statusInterno}:${xml.outboxStatus}`;
    return `
      <tr class="${changed ? 'status-changed' : ''}" onclick="openXmlDetails(${xml.id})" data-id="${xml.id}">
        <td>
          <div class="status-container">
            <span class="status-badge ${statusPrincipal.class}">
              <i class="fas ${statusPrincipal.icon}"></i>
              ${statusPrincipal.label}
            </span>
            <span class="status-badge ${xml.status}">
              <i class="fas ${statusConfig.icon}"></i>
              ${statusConfig.label}
            </span>
          </div>
        </td>
        <td>
          <div class="nf-cell">
            <span class="nf-number">${xml.numero}</span>
            <span class="nf-serie">Serie ${xml.serie}</span>
          </div>
        </td>
        <td>
          <span class="chave-cell" title="${xml.chave}">${formatChave(xml.chave)}</span>
        </td>
        <td>
          <span class="pedido-cell ${orderStatusClass}">
            ${orderLabel}
          </span>
          <span class="pedido-cell ${xml.tipoAssociacao === 'uso_consumo' ? 'pedido-status-selecao_manual' : 'pedido-status-encontrado'}">
            ${xml.tipoAssociacao === 'uso_consumo' ? 'Uso e consumo' : xml.tipoAssociacao === 'convencional' ? 'Convencional' : 'Classificação pendente'}
          </span>
        </td>
        <td>
          <span class="fornecedor-cell" title="${xml.fornecedor}">${xml.fornecedor}</span>
        </td>
        <td>
          <span class="valor-cell">${formatCurrency(xml.valorTotal)}</span>
        </td>
        <td>
          <span class="data-cell">${formatDate(xml.dataRecebimento)}</span>
        </td>
        <td>
          <div class="actions-cell">
            <button class="action-btn-table view" onclick="event.stopPropagation(); openXmlDetails(${xml.id})" title="Ver Detalhes">
              <i class="fas fa-eye"></i>
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join('');

  // Renderizar cards mobile
  cardsContainer.innerHTML = pageData.map(xml => {
    const statusConfig = getStatusConfig(xml.status);
    const statusPrincipal = getStatusPrincipalConfig(xml);
    const orderStatusClass = `pedido-status-${xml.pedidoStatus || 'aguardando_pesquisa'}`;
    const orderLabel = xml.pedidoErp || xml.pedidoStatusLabel || 'Aguardando pesquisa';
    return `
      <div class="xml-card" onclick="openXmlDetails(${xml.id})" data-id="${xml.id}">
        <div class="xml-card-header">
          <div class="xml-card-title">
            <span class="xml-card-nf">${xml.numero}</span>
            <span class="xml-card-fornecedor">${xml.fornecedor}</span>
          </div>
          <div class="xml-card-statuses">
            <span class="status-badge ${statusPrincipal.class}">
              <i class="fas ${statusPrincipal.icon}"></i>
              ${statusPrincipal.label}
            </span>
            <span class="status-badge ${xml.status}">
              <i class="fas ${statusConfig.icon}"></i>
              ${statusConfig.label}
            </span>
          </div>
        </div>
        <div class="xml-card-body">
          <div class="xml-card-item">
            <span class="xml-card-label">Pedido ERP</span>
            <span class="xml-card-value ${orderStatusClass}">${orderLabel}</span>
          </div>
          <div class="xml-card-item">
            <span class="xml-card-label">Classificação</span>
            <span class="xml-card-value">${xml.tipoAssociacao === 'uso_consumo' ? 'Uso e consumo' : xml.tipoAssociacao === 'convencional' ? 'Convencional' : 'Pendente'}</span>
          </div>
          <div class="xml-card-item">
            <span class="xml-card-label">Valor Total</span>
            <span class="xml-card-value valor">${formatCurrency(xml.valorTotal)}</span>
          </div>
          <div class="xml-card-item">
            <span class="xml-card-label">Data</span>
            <span class="xml-card-value">${formatDate(xml.dataRecebimento)}</span>
          </div>
          <div class="xml-card-item">
            <span class="xml-card-label">Serie</span>
            <span class="xml-card-value">${xml.serie}</span>
          </div>
          <div class="xml-card-chave">
            <span class="xml-card-label">Chave: </span>${xml.chave}
          </div>
        </div>
      </div>
    `;
  }).join('');
}

// ==========================================
// RESUMO
// ==========================================

function updateSummary() {
  document.getElementById('totalXmls').textContent = xmlsData.length;
  document.getElementById('totalProcessing').textContent =
    xmlsData.filter(x => getDashboardCategory(x) === 'processing').length;
  document.getElementById('totalDecision').textContent =
    xmlsData.filter(x => getDashboardCategory(x) === 'decision').length;
  document.getElementById('totalError').textContent =
    xmlsData.filter(x => getDashboardCategory(x) === 'error').length;
  document.getElementById('totalCompleted').textContent =
    xmlsData.filter(x => getDashboardCategory(x) === 'completed').length;
  document.getElementById('listCount').textContent = `${filteredData.length} registros`;
  document.querySelectorAll('[data-dashboard-filter]').forEach(card => {
    card.classList.toggle(
      'active-filter',
      card.getAttribute('data-dashboard-filter') === dashboardFilter
    );
  });
  renderBackgroundProcessing();
}

function getDashboardCategory(xml) {
  if (xml.statusInterno === 'PROCESS_COMPLETED') return 'completed';
  if (
    xml.statusInterno === 'ERROR' ||
    xml.outboxStatus === 'ABANDONED'
  ) return 'error';
  if (xml.isActive || xml.outboxStatus === 'FAILED') return 'processing';
  if (
    ['ORDER_SELECTION_PENDING', 'ORDER_NOT_FOUND', 'ORDER_READY'].includes(xml.statusInterno)
  ) return 'decision';
  return 'other';
}

function renderBackgroundProcessing() {
  const container = document.getElementById('backgroundList');
  if (!container) return;
  const active = xmlsData.filter(
    xml => xml.isActive || xml.outboxStatus === 'FAILED'
  );
  if (!active.length) {
    document.getElementById('backgroundSummary').textContent =
      'Nenhuma nota em processamento automático no momento.';
    container.innerHTML =
      '<div class="background-empty"><i class="fas fa-check-circle"></i> ' +
      'Nenhuma operação ativa no momento.</div>';
    return;
  }
  document.getElementById('backgroundSummary').textContent =
    active.length + ' nota(s) em andamento. Clique em expandir para acompanhar.';
  container.innerHTML = active.map(xml =>
    '<article class="background-item" onclick="openXmlDetails(' + xml.id + ')">' +
    '<div class="background-item-main"><strong>NF ' + xml.numero + '</strong>' +
    '<span>' + xml.fornecedor + ' · ' + formatCurrency(xml.valorTotal) + '</span></div>' +
    '<div><span class="background-stage">' + escapeHtml(xml.processingStage || xml.status) + '</span>' +
    '<p>' + escapeHtml(xml.processingDescription || '') + '</p>' +
    (xml.retryAt ? '<p class="retry-text">Nova tentativa prevista para ' +
      formatDate(xml.retryAt) + '</p>' : '') +
    (xml.processingError ? '<p class="retry-text">' + escapeHtml(xml.processingError) + '</p>' : '') +
    '</div><div class="background-time">Recebida ' + formatDate(xml.dataRecebimento) + '</div>' +
    '</article>'
  ).join('');
}

function scheduleRefresh() {
  if (refreshTimer) clearTimeout(refreshTimer);
  const hasActive = xmlsData.some(xml => xml.isActive);
  refreshTimer = setTimeout(fetchXmls, hasActive ? 4000 : 20000);
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;').replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

// ==========================================
// PAGINAÇÃO
// ==========================================

function renderPagination() {
  const totalPages = Math.ceil(filteredData.length / itemsPerPage);
  const paginationPages = document.getElementById('paginationPages');
  const start = (currentPage - 1) * itemsPerPage + 1;
  const end = Math.min(currentPage * itemsPerPage, filteredData.length);

  document.getElementById('paginationStart').textContent = filteredData.length > 0 ? start : 0;
  document.getElementById('paginationEnd').textContent = end;
  document.getElementById('paginationTotal').textContent = filteredData.length;

  document.getElementById('btnPrevPage').disabled = currentPage === 1;
  document.getElementById('btnNextPage').disabled = currentPage === totalPages || totalPages === 0;

  // Gerar botões de página
  let pagesHtml = '';
  const maxVisiblePages = 5;
  let startPage = Math.max(1, currentPage - Math.floor(maxVisiblePages / 2));
  let endPage = Math.min(totalPages, startPage + maxVisiblePages - 1);

  if (endPage - startPage < maxVisiblePages - 1) {
    startPage = Math.max(1, endPage - maxVisiblePages + 1);
  }

  for (let i = startPage; i <= endPage; i++) {
    pagesHtml += `<button class="page-btn ${i === currentPage ? 'active' : ''}" onclick="goToPage(${i})">${i}</button>`;
  }

  paginationPages.innerHTML = pagesHtml;
}

function goToPage(page) {
  currentPage = page;
  renderTable();
  renderPagination();
}

// ==========================================
// FILTROS
// ==========================================

function applyFilters() {
  const search = document.getElementById('searchInput').value.toLowerCase();
  const status = document.getElementById('filterStatus').value;
  const period = document.getElementById('filterPeriod').value;
  const sort = document.getElementById('filterSort').value;

  filteredData = xmlsData.filter(xml => {
    const matchDashboard = dashboardFilter === 'total' ||
      getDashboardCategory(xml) === dashboardFilter;
    // Filtro de busca
    const matchSearch = !search ||
      xml.numero.toLowerCase().includes(search) ||
      xml.chave.toLowerCase().includes(search) ||
      xml.fornecedor.toLowerCase().includes(search) ||
      (xml.pedidoErp && xml.pedidoErp.toLowerCase().includes(search)) ||
      (xml.tipoAssociacao && xml.tipoAssociacao.toLowerCase().includes(search)) ||
      (xml.pedidoStatusLabel && xml.pedidoStatusLabel.toLowerCase().includes(search));

    // Filtro de status
    const matchStatus = !status || xml.status === status;

    // Filtro de período
    let matchPeriod = true;
    if (period) {
      const xmlDate = new Date(xml.dataRecebimento);
      const today = new Date();
      today.setHours(0, 0, 0, 0);

      if (period === 'hoje') {
        const xmlDay = new Date(xmlDate);
        xmlDay.setHours(0, 0, 0, 0);
        matchPeriod = xmlDay.getTime() === today.getTime();
      } else if (period === 'semana') {
        const weekAgo = new Date(today);
        weekAgo.setDate(weekAgo.getDate() - 7);
        matchPeriod = xmlDate >= weekAgo;
      } else if (period === 'mes') {
        const monthAgo = new Date(today);
        monthAgo.setMonth(monthAgo.getMonth() - 1);
        matchPeriod = xmlDate >= monthAgo;
      }
    }

    return matchDashboard && matchSearch && matchStatus && matchPeriod;
  });

  // Ordenação
  filteredData.sort((a, b) => {
    switch (sort) {
      case 'recente':
        return new Date(b.dataRecebimento) - new Date(a.dataRecebimento);
      case 'antigo':
        return new Date(a.dataRecebimento) - new Date(b.dataRecebimento);
      case 'valor_desc':
        return b.valorTotal - a.valorTotal;
      case 'valor_asc':
        return a.valorTotal - b.valorTotal;
      default:
        return 0;
    }
  });

  currentPage = 1;
  updateSummary();
  renderTable();
  renderPagination();
}

// ==========================================
// NAVEGAÇÃO
// ==========================================

function openXmlDetails(id) {
  const xml = xmlsData.find(x => x.id === id);
  if (!xml) return;

  // Salvar dados no sessionStorage para a próxima página
  sessionStorage.setItem('selectedXml', JSON.stringify(xml));

  // Navegar para a página de detalhes
  window.location.href = `validacao?id=${id}`;
}

// ==========================================
// API PÚBLICA
// ==========================================

/**
 * Carrega dados de XMLs no frontend
 * @param {Array} xmls - Array de objetos XML
 * 
 * @example
 * window.loadXmlList([
 *   {
 *     id: 1,
 *     numero: 'NF-2024-001234',
 *     serie: '1',
 *     chave: '35240312345678000190550010000012341234567890',
 *     pedidoErp: 'PED-2024-5678',
 *     pedidoEncontrado: true,
 *     fornecedor: 'Distribuidora ABC',
 *     cnpj: '12.345.678/0001-90',
 *     valorTotal: 15750.00,
 *     dataRecebimento: '2024-03-15T14:30:00',
 *     status: 'pendente' // pendente, validado, divergente, rejeitado, processando
 *   }
 * ]);
 */
window.loadXmlList = function (xmls) {
  mockXmls.length = 0;
  mockXmls.push(...xmls);
  filteredData = [...xmls];
  currentPage = 1;
  updateSummary();
  renderTable();
  renderPagination();
};

/**
 * Atualiza o status de um XML específico
 * @param {number} id - ID do XML
 * @param {string} newStatus - Novo status
 */
window.updateXmlStatus = function (id, newStatus) {
  const xml = xmlsData.find(x => x.id === id);
  if (xml) {
    xml.status = newStatus;
    applyFilters();
  }
};

function applyFilters() {
  const search = document.getElementById('searchInput').value.toLowerCase();
  const status = document.getElementById('filterStatus').value;
  const period = document.getElementById('filterPeriod').value;
  const sort = document.getElementById('filterSort').value;

  filteredData = xmlsData.filter(xml => {
    const matchDashboard = dashboardFilter === 'total' ||
      getDashboardCategory(xml) === dashboardFilter;
    const matchSearch = !search ||
      xml.numero.toLowerCase().includes(search) ||
      xml.chave.toLowerCase().includes(search) ||
      xml.fornecedor.toLowerCase().includes(search) ||
      (xml.pedidoErp && xml.pedidoErp.toLowerCase().includes(search)) ||
      (xml.tipoAssociacao && xml.tipoAssociacao.toLowerCase().includes(search));

    const matchStatus = !status || xml.status === status;

    let matchPeriod = true;
    if (period) {
      const xmlDate = new Date(xml.dataRecebimento);
      const today = new Date();
      today.setHours(0, 0, 0, 0);

      if (period === 'hoje') {
        const xmlDay = new Date(xmlDate);
        xmlDay.setHours(0, 0, 0, 0);
        matchPeriod = xmlDay.getTime() === today.getTime();
      } else if (period === 'semana') {
        const weekAgo = new Date(today);
        weekAgo.setDate(weekAgo.getDate() - 7);
        matchPeriod = xmlDate >= weekAgo;
      } else if (period === 'mes') {
        const monthAgo = new Date(today);
        monthAgo.setMonth(monthAgo.getMonth() - 1);
        matchPeriod = xmlDate >= monthAgo;
      }
    }

    return matchDashboard && matchSearch && matchStatus && matchPeriod;
  });

  filteredData.sort((a, b) => {
    switch (sort) {
      case 'recente':
        return new Date(b.dataRecebimento) - new Date(a.dataRecebimento);
      case 'antigo':
        return new Date(a.dataRecebimento) - new Date(b.dataRecebimento);
      case 'valor_desc':
        return b.valorTotal - a.valorTotal;
      case 'valor_asc':
        return a.valorTotal - b.valorTotal;
      default:
        return 0;
    }
  });

  currentPage = 1;
  updateSummary();
  renderTable();
  renderPagination();
}

// ==========================================
// EVENT LISTENERS
// ==========================================

document.addEventListener('DOMContentLoaded', async function () {
  await fetchXmls();

  document.getElementById('searchInput').addEventListener('input', debounce(applyFilters, 300));
  document.getElementById('filterStatus').addEventListener('change', applyFilters);
  document.getElementById('filterPeriod').addEventListener('change', applyFilters);
  document.getElementById('filterSort').addEventListener('change', applyFilters);
  document.getElementById('pageSizeSelect').addEventListener('change', function () {
    itemsPerPage = Number(this.value);
    currentPage = 1;
    renderTable();
    renderPagination();
  });
  document.querySelectorAll('[data-dashboard-filter]').forEach(card => {
    const selectFilter = function () {
      const selected = card.getAttribute('data-dashboard-filter');
      dashboardFilter = dashboardFilter === selected ? 'total' : selected;
      currentPage = 1;
      applyFilters();
    };
    card.addEventListener('click', selectFilter);
    card.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') selectFilter();
    });
  });
  document.getElementById('backgroundToggle').addEventListener('click', function () {
    const section = document.getElementById('backgroundProcessing');
    const collapsed = section.classList.toggle('collapsed');
    this.querySelector('span').textContent = collapsed ? 'Expandir' : 'Minimizar';
    this.querySelector('i').className = collapsed
      ? 'fas fa-chevron-down'
      : 'fas fa-chevron-up';
  });

  document.getElementById('btnPrevPage').addEventListener('click', function () {
    if (currentPage > 1) {
      goToPage(currentPage - 1);
    }
  });

  document.getElementById('btnNextPage').addEventListener('click', function () {
    const totalPages = Math.ceil(filteredData.length / itemsPerPage);
    if (currentPage < totalPages) {
      goToPage(currentPage + 1);
    }
  });

  document.getElementById('btnRefresh').addEventListener('click', async function () {
    this.classList.add('loading');

    try {
      await fetchXmls();
    } finally {
      this.classList.remove('loading');
    }

    if (typeof window.onRefreshXmlList === 'function') {
      window.onRefreshXmlList();
    }
  });
});

// Debounce utility
function debounce(func, wait) {
  let timeout;
  return function executedFunction(...args) {
    const later = () => {
      clearTimeout(timeout);
      func(...args);
    };
    clearTimeout(timeout);
    timeout = setTimeout(later, wait);
  };
}

