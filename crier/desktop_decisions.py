"""Explicit local evidence reads; no execution or delivery permissions."""
import re
import tkinter as tk
from tkinter import ttk

from .desktop_practice import readonly_traversal


class DecisionPanel:
    def __init__(self, frame, *, send, epoch, details):
        self.send, self.epoch, self.details = send, epoch, details
        self.context = None
        self.rows = []
        self.selected = None
        self.revision = 0
        self.visible = False
        self.summary = tk.StringVar(value='Saved trade records appear here for the selected connection.')
        ttk.Label(frame, text='What happened?', style='Section.TLabel').pack(anchor='w')
        ttk.Label(frame, text='Saved trade events for this connection, available offline. For current order status, check the broker.',
                  wraplength=650, style='Muted.TLabel').pack(anchor='w', pady=6)
        controls = ttk.Frame(frame)
        controls.pack(fill='x', pady=6)
        self.choice = ttk.Combobox(controls, state='readonly', width=30)
        self.choice.pack(fill='x', expand=True)
        actions = ttk.Frame(controls)
        actions.pack(fill='x', pady=(6,0))
        self.choice.bind('<<ComboboxSelected>>', self.select)
        ttk.Button(actions, text='Refresh records', command=self.refresh).pack(side='left', padx=6)
        ttk.Button(actions, text='Detailed timeline', command=self.open_details).pack(side='left')
        body = ttk.Frame(frame)
        body.pack(fill='both', expand=True)
        self.text = tk.Text(body, wrap='word', state='disabled', height=8, font=('Segoe UI', 11))
        scroll = ttk.Scrollbar(body, orient='vertical', command=self.text.yview)
        scroll.pack(side='right', fill='y')
        self.text.pack(fill='both', expand=True)
        self.text.configure(yscrollcommand=scroll.set)
        readonly_traversal(self.text)
        self.summary.trace_add('write', self._render_text)
        self._render_text()

    def _render_text(self, *_):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        self.text.insert('1.0', self.summary.get())
        self.text.configure(state='disabled')

    def render_state(self, state):
        context = (self.epoch(), state.get('account'), state.get('environment'), state.get('mode'), bool(state.get('connected')))
        if context != self.context:
            self.context = context
            self.revision += 1
            execution = state.get('execution') or {}
            self._show_rows(sorted(execution.get('trades', []),
                                   key=lambda row: row.get('event', {}).get('created_at', ''), reverse=True)[:50])
            self.summary.set('Select a tracked trade to read its saved events.' if self.rows else
                             'No saved records are loaded for this connection.')
            if self.visible:
                self.refresh()

    def set_visible(self, visible):
        if visible and not self.visible:
            self.visible = True
            self.refresh()
        else:
            self.visible = visible

    def refresh(self):
        self.revision += 1
        ticket = (self.revision, self.epoch())
        def loaded(rows):
            if ticket != (self.revision, self.epoch()):
                return
            self._show_rows(rows, previous=self.selected)
            if self.selected is None:
                self.summary.set('No saved trade records for this connection. A fresh profile starts empty.')
            else:
                self.load()
        self.summary.set('Reading saved trade records. Failed reads appear in the status bar.')
        self.send('recent_trade_records', callback=loaded)

    def _show_rows(self, rows, previous=None):
        self.rows = rows
        labels = []
        for row in rows:
            symbol = row.get('event', {}).get('symbol', '')
            if not isinstance(symbol, str) or not re.fullmatch(r'[A-Z0-9.]{1,32}', symbol):
                symbol = 'Tracked trade'
            labels.append(symbol + ' · ' + str(row['id'])[:8])
        self.choice.configure(values=labels)
        if rows:
            index = next((i for i, row in enumerate(rows) if row['id'] == previous), 0)
            self.choice.current(index)
            self.selected = rows[index]['id']
        else:
            self.choice.set('')
            self.selected = None

    def select(self, *_):
        index = self.choice.current()
        self.selected = self.rows[index]['id'] if 0 <= index < len(self.rows) else None
        self.load()

    def load(self):
        if self.selected is None:
            return
        self.revision += 1
        ticket = (self.revision, self.epoch(), self.selected)
        def loaded(report):
            if ticket != (self.revision, self.epoch(), self.selected):
                return
            if not isinstance(report, dict) or report.get('trade_id') != self.selected:
                self.summary.set('Matching local evidence is unavailable. Inspect the detailed timeline.')
                return
            from .decision_summary import describe_decisions
            self.summary.set('Recent recorded steps (oldest to newest):\n\n' + '\n\n'.join(describe_decisions(report.get('timeline', []))))
        self.summary.set('Reading local evidence. A failed read is reported in the status bar; you can retry this read.')
        self.send('diagnostics', self.selected, callback=loaded)

    def open_details(self):
        if self.selected is not None:
            self.details(self.selected)
