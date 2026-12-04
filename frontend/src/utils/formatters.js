export const formatDate = (dateString) => {
  if (!dateString) return 'N/A';
  const date = new Date(dateString);
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  }).format(date);
};

export const getStatusConfig = (status) => {
  switch (status?.toLowerCase()) {
    case 'draft':
      return {
        label: 'Draft',
        bg: 'bg-amber-500/10',
        text: 'text-amber-400',
        border: 'border-amber-500/30',
        dot: 'bg-amber-400'
      };
    case 'queued':
      return {
        label: 'Queued',
        bg: 'bg-brand-500/10',
        text: 'text-brand-300',
        border: 'border-brand-500/30',
        dot: 'bg-brand-400'
      };
    case 'planning':
      return {
        label: 'Planning',
        bg: 'bg-brand-500/10',
        text: 'text-brand-300',
        border: 'border-brand-500/30',
        dot: 'bg-brand-400'
      };
    case 'developing':
    case 'in_progress':
      return {
        label: status.toLowerCase() === 'developing' ? 'Developing' : 'In Progress',
        bg: 'bg-brand-500/10',
        text: 'text-brand-300',
        border: 'border-brand-500/30',
        dot: 'bg-brand-400'
      };
    case 'completed':
      return {
        label: 'Completed',
        bg: 'bg-emerald-500/10',
        text: 'text-emerald-400',
        border: 'border-emerald-500/30',
        dot: 'bg-emerald-400'
      };
    case 'failed':
      return {
        label: 'Failed',
        bg: 'bg-rose-500/10',
        text: 'text-rose-400',
        border: 'border-rose-500/30',
        dot: 'bg-rose-400'
      };
    default:
      return {
        label: status || 'Unknown',
        bg: 'bg-slate-500/10',
        text: 'text-slate-400',
        border: 'border-slate-500/30',
        dot: 'bg-slate-400'
      };
  }
};
