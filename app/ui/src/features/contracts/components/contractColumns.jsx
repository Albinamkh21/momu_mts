import React from 'react';
import { CONTRACT_STATUS_OPTIONS } from './contractFilterFields';

const STATUS_LABELS = Object.fromEntries(CONTRACT_STATUS_OPTIONS.map((o) => [o.value, o.label]));
const formatDateDmy = (val) => {
  if (!val) return '';
  const m = String(val).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (m) return `${m[3]}-${m[2]}-${m[1]}`;
  const d = new Date(val);
  if (Number.isNaN(d.getTime())) return String(val);
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const yyyy = d.getFullYear();
  return `${dd}-${mm}-${yyyy}`;
};

export const getContractColumns = ({ onView, onEdit, onViewRightHolder, onViewAnnexes, onOpenFolder, getLocalFolderUrl, onUploadFile }) => [
  { field: 'id', headerName: 'ID', width: 70, sortable: true },
  {
    field: 'contract_number',
    headerName: 'Номер договора',
    flex: 0.28,
    sortable: true,
    cellRenderer: (params) => {
      if (!params.data) return <span style={{ color: '#aaa' }}>Загрузка...</span>;
      return (
        <span className="grid-link" onClick={() => onView && onView(params.data.id)}>
          {params.value}
        </span>
      );
    },
  },
  {
    field: 'right_holder_name',
    headerName: 'Правообладатель',
    flex: 2, 
    sortable: false,
    cellRenderer: (params) => {
      if (!params.data) return <span style={{ color: '#aaa' }}>Загрузка...</span>;
      return (
        <span
          className="grid-link"
          onClick={() => onViewRightHolder && onViewRightHolder(params.data.rights_holder_id)}
        >
          {params.data.right_holder_name || `ID: ${params.data.rights_holder_id}`}
        </span>
      );
    },
  },
  {
    field: 'status',
    headerName: 'Статус',
    width: 120,
    sortable: true,
    valueFormatter: (p) => STATUS_LABELS[p.value] || p.value,
  },
  { field: 'valid_from', headerName: 'Действует с', width: 120, sortable: true, valueFormatter: (p) => formatDateDmy(p.value) },
  { field: 'valid_to', headerName: 'Действует до', width: 120, sortable: true, valueFormatter: (p) => formatDateDmy(p.value) },
  {
    field: 'auto_renewal',
    headerName: 'Автопролонгация',
    width: 100,
    sortable: true,
    valueFormatter: (p) => (p.value ? 'Да' : 'Нет'),
  },
  {
    field: 'comments',
    headerName: 'Комментарии',
    width: 200,
     flex: 0.6, 
    sortable: false,
  },
  {
    headerName: '',
    width: 250, // 👈 Расширили колонку действий, чтобы поместились все иконки
    sortable: false,
    filter: false,
    cellRenderer: (params) => {
      if (!params.data) return null;
      const btnStyle = {
        width: '28px',
        height: '28px',
        padding: 0,
        margin: 0,
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        fontSize: '0.95rem',
        lineHeight: 1,
        boxSizing: 'border-box',
      };
      return (
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
          <button
            type="button"
            className="btn-sm"
            style={btnStyle}
            onClick={() => onOpenFolder && onOpenFolder(params.data)}
            title="Открыть папку договора"
          >
            📥
          </button>
          <a
            href={getLocalFolderUrl(params.data)}
            className="btn btn-icon btn-secondary contract-action-btn"
            style={btnStyle}
            title="Открыть папку в Проводнике"
            onClick={(e) => {
              if (!params.data.file_path) e.preventDefault();
            }}
            width
          >
            📁
          </a>
          <button
            type="button"
            className="btn-sm"
            style={btnStyle}
            onClick={() => onViewAnnexes && onViewAnnexes(params.data.id, params.data.contract_number)}
            title="Приложения к договору"
          >
            📌
          </button>
          <button
            type="button"
            className="btn-sm"
            style={btnStyle}
            onClick={() => onEdit && onEdit(params.data.id)}
            title="Редактировать договор"
          >
            ✎
          </button>
          <button
            type="button"
            className="btn-sm"
            style={btnStyle}
            onClick={() => onUploadFile && onUploadFile(params.data)}
            title="Загрузить файл в папку договора"
          >
            +
          </button>
          <button
            type="button"
            className="btn-sm btn-danger"
            style={btnStyle}
            onClick={() => params.context.requestDelete(params.data)}
            title="Удалить договор"
          >
            🗑
          </button>
        </div>
      );
    },
  },
];