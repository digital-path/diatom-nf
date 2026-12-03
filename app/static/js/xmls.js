// ==========================================
// DADOS MOCK - SIMULAÇÃO DE XMLs
// ==========================================

let xmlsData = [];

// ==========================================
// VARIÁVEIS GLOBAIS
// ==========================================

let currentPage = 1;
const itemsPerPage = 10;
let filteredData = [];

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
      fornecedor: xml.fornecedor,
      cnpj: xml.cnpj,
      valorTotal: xml.valor_total,
      dataRecebimento: xml.data_recebimento,
      status: xml.status
    }));

    filteredData = [...xmlsData];
    currentPage = 1;

    updateSummary();
    renderTable();
    renderPagination();
  } catch (error) {
    console.error(error);

    filteredData = [];
    updateSummary();
    renderTable();
    renderPagination();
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
      label: 'Pendente',
      icon: 'fa-clock'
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
    return `
      <tr onclick="openXmlDetails(${xml.id})" data-id="${xml.id}">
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
  document.getElementById('totalXmls').textContent = filteredData.length;
  document.getElementById('totalPending').textContent = filteredData.filter(x => x.status === 'pendente').length;
  document.getElementById('totalValidated').textContent = filteredData.filter(x => x.status === 'validado').length;
  document.getElementById('totalDivergent').textContent = filteredData.filter(x => x.status === 'divergente').length;
  document.getElementById('listCount').textContent = `${filteredData.length} registros`;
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
    // Filtro de busca
    const matchSearch = !search ||
      xml.numero.toLowerCase().includes(search) ||
      xml.chave.toLowerCase().includes(search) ||
      xml.fornecedor.toLowerCase().includes(search) ||
      (xml.pedidoErp && xml.pedidoErp.toLowerCase().includes(search)) ||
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

    return matchSearch && matchStatus && matchPeriod;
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
    const matchSearch = !search ||
      xml.numero.toLowerCase().includes(search) ||
      xml.chave.toLowerCase().includes(search) ||
      xml.fornecedor.toLowerCase().includes(search) ||
      (xml.pedidoErp && xml.pedidoErp.toLowerCase().includes(search));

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

    return matchSearch && matchStatus && matchPeriod;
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

