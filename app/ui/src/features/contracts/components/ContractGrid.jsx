import React, { useMemo } from 'react';
import { DataGrid } from '../../../components/shared/DataGrid';
import { getContractColumns } from './contractColumns';

export const ContractGrid = ({ 
  fetchContracts, 
  filters, 
  onView, 
  onEdit, 
  onDelete, 
  onViewRightHolder,
  onViewAnnexes,
  searchTrigger,
  onOpenFolder,
  getLocalFolderUrl,
  onUploadFile,
}) => {
  const columnDefs = useMemo(
    () => getContractColumns({ onView, onEdit, onViewRightHolder, onViewAnnexes, onOpenFolder, getLocalFolderUrl, onUploadFile }),
    [onView, onEdit, onViewRightHolder, onViewAnnexes, onOpenFolder, getLocalFolderUrl, onUploadFile]
  );

  return (
    <DataGrid
      columnDefs={columnDefs}
      fetchRows={fetchContracts}
      filters={filters}
      searchTrigger={searchTrigger}
      deleteConfirm={{
        getMessage: (row) => `Удалить договор "${row.contract_number}"?`,
        onConfirm: (row) => onDelete && onDelete(row.id),
      }}
    />
  );
};
