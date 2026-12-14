import React, { useState, useRef, useEffect } from 'react';
import { uploadCatalogV2, downloadCatalogWithUsage, deleteLabelData, getLabels, getRightUsageTypes, getUsers, downloadCatalogReadyFile } from './api/catalog.api';
import { useTaskLogs } from '../../hooks/useTaskLogs';
import TaskLogsPanel from '../../components/TaskLogsPanel';
import { ConfirmModal } from '../../components/ConfirmModal';

export function CatalogPage() {
  const [currentUser] = useState(() => {
  const saved = localStorage.getItem('user');
  return saved ? JSON.parse(saved) : null;
});

  const currentUserId = currentUser?.id;
  const [uploading, setUploading] = useState(false);
  const [downloadLoading, setDownloadLoading] = useState(false);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const [labelId, setLabelId] = useState('');
  const [labels, setLabels] = useState([]);
  const [usageTypes, setUsageTypes] = useState([]);
  const [users, setUsers] = useState([]);
  const [userId, setUserId] = useState('');
  const [rightUsageTypeId, setRightUsageTypeId] = useState('');
  const [exportFormat, setExportFormat] = useState('');
  const [message, setMessage] = useState('');
  const fileInputRef = useRef();
  const [activeTaskId, setActiveTaskId] = useState(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [downloadUrl, setDownloadUrl] = useState(null);

  const { logs, setLogs } = useTaskLogs(activeTaskId);

  useEffect(() => {
    getLabels().then(setLabels).catch(() => setLabels([]));
    getRightUsageTypes().then(setUsageTypes).catch(() => setUsageTypes([]));
    getUsers().then(setUsers).catch(() => setUsers([]));
  }, []);

  const handleUpload = async (e) => {
    e.preventDefault();
    const file = fileInputRef.current?.files[0];
    if (!file || !labelId) {
      setMessage('Выберите файл и лейбл!');
      return;
    }

    setUploading(true);
    setMessage('⏳ Запуск загрузки...');
    setLogs([]);
    setActiveTaskId(null);
    setDownloadUrl(null);

    try {
      const res = await uploadCatalogV2(file, labelId);
      if (res.task_id) {
        setActiveTaskId(res.task_id);
        setMessage('⚙️ Файл загружается, обработка в фоне. Логи появятся ниже...');
      } else {
        setMessage('✅ Файл успешно загружен и обработан');
        if (fileInputRef.current) fileInputRef.current.value = '';
        const freshLabels = await getLabels();
        setLabels(freshLabels);
        setUploading(false);
      }
    } catch (err) {
      setMessage('❌ Ошибка при загрузке: ' + (err.response?.data?.message || err.message));
      setUploading(false);
    }
  };

  // --- Обработчик выгрузки (скачивания) ---
  const handleDownload = async (e) => {
    e.preventDefault();
    setDownloadLoading(true);
    setMessage('⏳ Запуск генерации...');
    setLogs([]);
    setActiveTaskId(null);
    setDownloadUrl(null);

    try {
      const res = await downloadCatalogWithUsage(labelId, rightUsageTypeId, exportFormat === '' ? null : exportFormat);
      if (res.task_id) {
        setActiveTaskId(res.task_id);
        setMessage('⚙️ Файл формируется. Логи ниже...');
      } else {
        setMessage('❌ Не удалось получить task_id');
        setDownloadLoading(false);
      }
    } catch (err) {
      setMessage('❌ Ошибка запуска: ' + err.message);
      setDownloadLoading(false);
    }
  };

  // --- Обработчик удаления ---
  const handleDelete = (e) => {
    e.preventDefault();
    console.log('Запуск удаления для labelId:', labelId);
    if (!labelId) return;
    setConfirmDeleteOpen(true);
  };

  const performDelete = async () => {
    setConfirmDeleteOpen(false);
    setDeleteLoading(true);
    setMessage('⏳ Запуск удаления...');
    setLogs([]);
    setActiveTaskId(null);


    try {
      const res = await deleteLabelData(labelId);
      if (res.task_id) {
        setActiveTaskId(res.task_id);
        setMessage('🗑️ Удаление в фоне. Логи ниже...');
      } else {
        setMessage('✅ Данные удалены');
        const freshLabels = await getLabels();
        setLabels(freshLabels);
        setLabelId('');
        setDeleteLoading(false);
      }
    } catch (err) {
      setMessage('❌ Ошибка при удалении');
      setDeleteLoading(false);
    }
  };

    useEffect(() => {
      if (!activeTaskId || logs.length === 0) return;

      // Ищем финальный лог среди ВСЕХ сообщений, а не только последнего
      const finalLog = logs.find((l) =>
        l?.message && (
          l.message.includes('Скачать:') ||
          l.message.includes('Нет данных') ||
          l.message.includes('не найдено') ||
          l.message.includes('❌')
        )
      );
      if (!finalLog) return;

      // Снимаем лоадеры — раз пришёл финальный лог
      setUploading(false);
      setDownloadLoading(false);
      setDeleteLoading(false);

      if (finalLog.message.includes('Скачать:')) {
        const filename = finalLog.message.split('Скачать:').pop().trim();
        setDownloadUrl(filename);
        return;
      }

      if (
        finalLog.message.includes('Нет данных') ||
        finalLog.message.includes('не найдено')
      ) {
        setDownloadUrl(null);
        setMessage('ℹ️ Данных для выгрузки не найдено');
        return;
      }

      if (finalLog.message.includes('❌')) {
        setMessage(finalLog.message);
      }
    }, [logs, activeTaskId]);

  return (
    <div className="page-container">
      <h1 className="page-title">Работа с каталогом</h1>

      <form onSubmit={handleUpload} className="action-section">
        <div className="form-group">
          <label className="form-label">Загрузить файл (.xlsx, .csv):</label>
          <input type="file" ref={fileInputRef} accept=".xlsx,.csv" disabled={uploading} className="form-control" />
        </div>
        <div className="form-group">
          <label className="form-label">Лейбл:</label>
          <select 
            value={labelId} 
            onChange={e => setLabelId(e.target.value)} 
            className="form-control" 
            disabled={uploading}
          >
            <option value="">Выберите лейбл</option>
            {labels.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
          
          <button type="submit" disabled={uploading} className="btn btn-primary">
            {uploading ? 'Загрузка...' : 'Загрузить в базу'}
          </button>
        </div>
      </form>

      <hr className="divider" />

      <form onSubmit={handleDownload} className="action-section">
        <div className="form-group">
          <label className="form-label">Экспорт данных:</label>
          <select value={labelId} onChange={e => setLabelId(e.target.value)} className="form-control">
            <option value="">Все доступные лейблы</option>
            {labels.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
        </div>
        <div className="form-group">
          <label className="form-label">Тип использования:</label>
          <select value={rightUsageTypeId} onChange={e => setRightUsageTypeId(e.target.value)} className="form-control">
          
            {usageTypes.map(u => <option key={u.id} value={u.id}>{u.label || u.code}</option>)}
          </select>
        </div>
        <div className="form-group">
          <label className="form-label">Формат выгрузки:</label>
          <select value={exportFormat} onChange={e => setExportFormat(e.target.value)} className="form-control">
            <option value="default">Основной формат (по умолчанию)</option>
            <option value="separate_by_rights">Отдельные каталоги по Авторские/Смежные</option>
            <option value="100plus100">100+100</option>
          </select>
        </div>
        <div className="form-group">
          <button type="submit" disabled={downloadLoading} className="btn btn-primary">
            {downloadLoading ? 'Сборка...' : 'Выгрузить данные каталога'}
          </button>
        </div>
        {downloadUrl && (
            <div className="form-group" style={{ marginTop: '16px' }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={async () => {
                  try {
                    await downloadCatalogReadyFile(downloadUrl);
                  } catch (err) {
                    console.error(err);
                    setMessage('❌ Не удалось скачать файл каталога');
                  }
                }}
              >
                Скачать файл каталога
              </button>
            </div>
          )}
      </form>

      <hr className="divider" />

      <form onSubmit={handleDelete} className="action-section">
        <div className="form-group">
          <label className="form-label">Очистка данных (Danger Zone):</label>
          <select value={labelId} onChange={e => setLabelId(e.target.value)} className="form-control">
            <option value="">Выберите лейбл для удаления</option>
            {labels.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
          <button type="submit" disabled={deleteLoading || !labelId} className="btn btn-danger">
            {deleteLoading ? 'Удаление...' : 'Удалить данные'}
          </button>
        </div>
      </form>

      {message && (
        <div className={`alert-message ${message.includes('❌') ? 'error' : 'success'}`}>
          {message}
        </div>
      )}

      <TaskLogsPanel
        activeTaskId={activeTaskId}
        logs={logs}
        onClose={() => {
          setActiveTaskId(null);
          setUploading(false);
          setDownloadLoading(false);
          setDeleteLoading(false);
          setLogs([]);
          setDownloadUrl(null);
        }}
      />

      <ConfirmModal
        open={confirmDeleteOpen}
        title="Подтверждение удаления"
        message="Вы уверены, что хотите удалить ВСЕ данные по этому лейблу?"
        confirmLabel="Удалить"
        danger
        onConfirm={performDelete}
        onCancel={() => setConfirmDeleteOpen(false)}
      />
    </div>
  );
}