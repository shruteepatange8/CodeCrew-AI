import React, { useMemo, useState } from 'react';
import { Folder, FolderOpen, FileCode, ChevronRight, ChevronDown } from 'lucide-react';

const toTree = (files = []) => {
  const root = {};

  for (const file of files) {
    const parts = file.path.split('/').filter(Boolean);
    let current = root;

    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i];
      const isFile = i === parts.length - 1;

      if (!current[part]) {
        current[part] = {
          name: part,
          type: isFile ? 'file' : 'folder',
          path: isFile ? file.path : parts.slice(0, i + 1).join('/'),
          children: isFile ? undefined : [],
          fileId: isFile ? file.id : undefined,
          language: file.language,
        };
      }

      if (!isFile) {
        current = current[part].children;
      }
    }
  }

  const buildList = (node) => Object.values(node).map((item) => {
    if (item.type === 'folder') {
      return { ...item, children: buildList(item.children) };
    }
    return item;
  });

  return buildList(root);
};

const TreeItem = ({ item, activeFile, onSelectFile, depth = 0 }) => {
  const [isOpen, setIsOpen] = useState(true);

  if (item.type === 'folder') {
    return (
      <div>
        <button
          onClick={() => setIsOpen(!isOpen)}
          className="w-full flex items-center gap-1.5 py-1 px-2 text-xs text-slate-300 hover:bg-slate-800/80 rounded transition-colors text-left font-mono"
          style={{ paddingLeft: `${depth * 12 + 8}px` }}
        >
          {isOpen ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
          {isOpen ? <FolderOpen className="w-3.5 h-3.5 text-amber-400/90" /> : <Folder className="w-3.5 h-3.5 text-amber-400/90" />}
          <span>{item.name}</span>
        </button>
        {isOpen && item.children && (
          <div>
            {item.children.map((child, idx) => (
              <TreeItem
                key={`${item.name}-${child.name}-${idx}`}
                item={child}
                activeFile={activeFile}
                onSelectFile={onSelectFile}
                depth={depth + 1}
              />
            ))}
          </div>
        )}
      </div>
    );
  }

  const isSelected = activeFile === item.path || activeFile === item.name;

  return (
    <button
      onClick={() => onSelectFile(item.path)}
      className={`w-full flex items-center gap-1.5 py-1 px-2 text-xs font-mono rounded transition-colors text-left ${
        isSelected
          ? 'bg-brand-500/20 text-brand-300 border border-brand-500/30'
          : 'text-slate-400 hover:bg-slate-800/50 hover:text-slate-200'
      }`}
      style={{ paddingLeft: `${depth * 12 + 8}px` }}
    >
      <FileCode className="w-3.5 h-3.5 text-blue-400 shrink-0" />
      <span className="truncate">{item.name}</span>
    </button>
  );
};

export const FileExplorer = ({
  files = [],
  activeFile,
  onSelectFile,
  loading = false,
  error = null
}) => {
  const fileTree = useMemo(() => toTree(files), [files]);

  return (
    <div className="h-full flex flex-col bg-slate-900/90 border-r border-slate-800/80">
      <div className="px-3 py-2.5 border-b border-slate-800 flex items-center justify-between">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-400 font-mono">
          File Explorer
        </span>
        <span className="text-[10px] bg-slate-800 text-slate-400 px-1.5 py-0.5 rounded border border-slate-700">
          {files.length || 0}
        </span>
      </div>
      <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
        {loading && (
          <div role="status" className="text-[11px] text-slate-400 px-2 py-2 font-mono">
            Refreshing project files...
          </div>
        )}
        {error && (
          <div role="alert" className="text-[11px] text-rose-300 px-2 py-2 font-mono">
            {error}
          </div>
        )}
        {!loading && fileTree.length === 0 ? (
          <div className="text-[11px] text-slate-500 pt-4 px-2 font-mono">
            {error ? 'Project files could not be loaded.' : 'No generated files yet.'}
          </div>
        ) : fileTree.length > 0 ? (
          fileTree.map((item, idx) => (
            <TreeItem
              key={`${item.name}-${idx}`}
              item={item}
              activeFile={activeFile}
              onSelectFile={onSelectFile}
            />
          ))
        ) : null}
      </div>
    </div>
  );
};
