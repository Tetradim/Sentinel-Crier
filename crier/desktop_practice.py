"""Optional help window. This module has no worker or account reference."""
import tkinter as tk
from tkinter import ttk
import webbrowser
from .customer_guide import load_guide, SUPPORT_URL


def readonly_traversal(widget):
    def move(event,back=False):
        target=event.widget.tk_focusPrev() if back else event.widget.tk_focusNext()
        if target is not None: target.focus_set()
        return 'break'
    widget.configure(takefocus=True)
    widget.bind('<Tab>',move)
    widget.bind('<Shift-Tab>',lambda event:move(event,True))
    if widget.tk.call('tk','windowingsystem')=='x11':
        widget.bind('<ISO_Left_Tab>',lambda event:move(event,True))


class FeatureTutorial:
    sections = (
        ('Connect a broker', 'Open Account and verify your brokerage connection. Start with a paper account to practice.'),
        ('Trade and mirror', 'Use Trade to review and submit an order. A Host can invite a Receiver to follow trade instructions using its own broker account. Review and enable the receiver before expecting it to trade.'),
        ('Send fill alerts', 'Use Alerts setup to send broker fill notifications to Discord. Fill alerts are separate from mirrored orders.'),
        ('Check orders and recover', 'Open Positions, Orders, or What happened? to see broker and local status. If the host sleeps or closes before sending an exit, the receiver can still have an open position. Check open positions and working orders at the broker.'),
        ('Pause or stop', 'Pause entries to block new buys. Stop all shuts down Crier routes. Orders already accepted by the broker can remain working.'),
    )

    def __init__(self, parent, on_dismiss):
        self.window = window = tk.Toplevel(parent)
        window.title('Crier feature tutorial')
        window.transient(parent)
        window.geometry('620x520')
        window.minsize(440, 320)
        frame = ttk.Frame(window, padding=20)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Get to know Crier', style='Title.TLabel').pack(anchor='w')
        ttk.Label(frame, text='Connect an account, trade or share instructions, and track what happened.',
                  style='Muted.TLabel', wraplength=400).pack(anchor='w', pady=(4, 14))

        area = ttk.Frame(frame)
        area.pack(fill='both', expand=True)
        body = tk.Text(area, wrap='word', padx=12, pady=10, font=('Segoe UI', 10))
        scroll = ttk.Scrollbar(area, orient='vertical', command=body.yview)
        body.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        body.pack(side='left', fill='both', expand=True)
        body.tag_configure('heading', font=('Segoe UI', 11, 'bold'))
        for index, (heading, detail) in enumerate(self.sections):
            if index:
                body.insert('end', '\n\n')
            body.insert('end', heading + '\n', 'heading')
            body.insert('end', detail)
        body.configure(state='disabled')
        readonly_traversal(body)

        def dismiss():
            on_dismiss()
            window.destroy()

        self.dismiss = ttk.Button(frame, text='Done', style='Accent.TButton', command=dismiss)
        self.dismiss.pack(anchor='e', pady=(12, 0))
        window.protocol('WM_DELETE_WINDOW', dismiss)
        window.bind('<Escape>', lambda event: dismiss())
        self.dismiss.focus_set()


class PracticeWindow:
    def __init__(self,parent):
        self.guide=load_guide()
        self.window=tk.Toplevel(parent)
        self.window.title('Optional paper practice')
        self.window.geometry('760x560'); self.window.minsize(520,360)
        frame=ttk.Frame(self.window,padding=16); frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='Optional paper practice',font=('Segoe UI',16,'bold')).pack(anchor='w',pady=(0,8))
        ttk.Label(frame,text='Choose a guide. No connection, publishing or order action is performed.').pack(anchor='w')
        self.selector=ttk.Combobox(frame,state='readonly',values=[j.title for j in self.guide.journeys])
        self.selector.pack(fill='x',pady=8); self.selector.current(0)
        area=ttk.Frame(frame); area.pack(fill='both',expand=True)
        self.body=tk.Text(area,wrap='word',state='disabled',padx=8,pady=8)
        scroll=ttk.Scrollbar(area,orient='vertical',command=self.body.yview)
        self.body.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y'); self.body.pack(side='left',fill='both',expand=True)
        readonly_traversal(self.body)
        actions=ttk.Frame(frame); actions.pack(fill='x',pady=(10,0))
        self.support=ttk.Button(actions,text='Open support (GitHub Issues)',command=lambda:webbrowser.open(SUPPORT_URL))
        self.support.pack(side='left')
        ttk.Button(actions,text='Return to Crier',command=self.window.destroy).pack(side='right')
        self.selector.bind('<<ComboboxSelected>>',lambda event:self.render())
        self.window.bind('<Escape>',lambda event:self.window.destroy())
        self.render(); self.selector.focus_set()

    def render(self):
        purpose=self.guide.journeys[self.selector.current()].id
        self.body.configure(state='normal'); self.body.delete('1.0','end')
        self.body.insert('1.0',self.guide.text(purpose)); self.body.configure(state='disabled')
        self.body.yview_moveto(0)
