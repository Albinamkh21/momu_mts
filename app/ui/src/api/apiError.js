const FIELD_LABELS = {
  related_rights_percent: 'Смежные права (%)',
  author_rights_percent: 'Авторские права (%)',
  composer_percent: 'Композитор (%)',
  lyricist_percent: 'Автор текста (%)',
  title: 'Название',
  contract_number: 'Номер договора',
};

function translateValidationMsg(msg = '', ctx = {}) {
  if (msg.includes('less than or equal to')) {
    const max = ctx?.le ?? msg.match(/less than or equal to\s+([^\s;]+)/i)?.[1];
    return max ? `не должно превышать ${max}` : 'превышено допустимое значение';
  }
  if (msg.includes('greater than or equal to')) {
    const min = ctx?.ge ?? msg.match(/greater than or equal to\s+([^\s;]+)/i)?.[1];
    return min ? `должно быть не меньше ${min}` : 'значение меньше допустимого';
  }
  if (msg.includes('Field required')) {
    return 'обязательное поле';
  }
  if (msg.includes('valid number') || msg.includes('valid float') || msg.includes('valid int')) {
    return 'должно быть числом';
  }
  if (msg.includes('valid string')) {
    return 'должно быть строкой';
  }
  return msg;
}

function formatFieldPath(loc) {
  if (!Array.isArray(loc)) return '';

  const parts = loc.filter((p) => p !== 'body' && p !== 'query' && p !== 'path');
  if (parts.length === 0) return '';

  const formatted = [];
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i];
    if (typeof part === 'number' || /^\d+$/.test(String(part))) {
      const idx = Number(part) + 1;
      formatted.push(`строка ${idx}`);
    } else {
      formatted.push(FIELD_LABELS[part] || part);
    }
  }

  return formatted.join(' — ');
}

export const formatApiError = (err, fallbackMessage) => {
  const detail = err?.response?.data?.detail;

  if (typeof detail === 'string') {
    return detail;
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const path = formatFieldPath(item.loc);
          const textMsg = translateValidationMsg(item.msg, item.ctx);
          return path ? `${path}: ${textMsg}` : textMsg;
        }
        return '';
      })
      .filter(Boolean);

    if (messages.length > 0) {
      return messages.join('; ');
    }
  }

  if (detail && typeof detail === 'object') {
    return translateValidationMsg(detail.msg, detail.ctx) || detail.msg || fallbackMessage;
  }

  return fallbackMessage;
};