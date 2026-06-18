import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity,
  ArrowRight,
  BarChart3,
  Bot,
  CalendarDays,
  CheckCircle2,
  Clock3,
  Code2,
  Database,
  Phone,
  Shield,
  Sparkles,
  Settings,
  Users,
  Workflow,
} from 'lucide-react';
import './style.css';

const API = 'http://localhost:8000/api';

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error instanceof Error ? error.message : String(error) };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="login">
          <div>
            <h1>Frontend error</h1>
            <p>Приложение упало в браузере. Обнови страницу после исправления.</p>
            <pre>{this.state.message}</pre>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function getStoredValue(key) {
  try {
    return window.localStorage.getItem(key) || '';
  } catch {
    return '';
  }
}

function setSession(token, role) {
  window.localStorage.setItem('token', token);
  window.localStorage.setItem('role', role);
}

function clearSession() {
  window.localStorage.removeItem('token');
  window.localStorage.removeItem('role');
}

function makeBlock(index = 1) {
  return {
    id: `block_${Date.now()}_${index}`,
    type: index === 1 ? 'start' : 'message',
    label: index === 1 ? 'Старт' : `Блок ${index}`,
    triggers: index === 1 ? ['запись', 'консультация'] : [],
    answer: '',
    next_id: '',
    listen_mode: index === 1 ? 'after' : 'off',
    actions: [],
  };
}

function makeAction(index = 1) {
  return {
    id: `action_${Date.now()}_${index}`,
    type: 'kb_lookup',
    method: 'POST',
    url: '',
    target: '',
    notes: '',
  };
}

const BLOCK_PRESETS = {
  greeting: {
    type: 'start',
    label: 'Приветствие',
    triggers: ['алло', 'здравствуйте'],
    answer: 'Здравствуйте. Подскажите, пожалуйста, по какому вопросу вы звоните?',
    listen_mode: 'after',
    actions: [],
  },
  crm_check: {
    type: 'crm',
    label: 'Проверка CRM',
    triggers: ['когда я записан', 'моя запись'],
    answer: 'Сейчас проверю вашу запись и данные в CRM.',
    listen_mode: 'off',
    actions: [{ ...makeAction(1), type: 'crm_lookup', target: 'CRM клиента', notes: 'Поиск по номеру' }],
  },
  consultation: {
    type: 'knowledge',
    label: 'Консультация',
    triggers: ['цена', 'стоимость', 'услуга'],
    answer: 'Сейчас быстро подскажу по базе знаний и помогу с выбором услуги.',
    listen_mode: 'after',
    actions: [
      { ...makeAction(1), type: 'kb_lookup', target: 'Markdown knowledge base', notes: 'Проверить БЗ' },
      { ...makeAction(2), type: 'ai_fallback', target: 'LLM', notes: 'Если точного ответа в БЗ нет' },
    ],
  },
  booking: {
    type: 'booking',
    label: 'Запись клиента',
    triggers: ['записаться', 'хочу записаться'],
    answer: 'Подскажите, пожалуйста, на какую процедуру вы хотите записаться и какое время вам удобно.',
    listen_mode: 'after',
    actions: [
      { ...makeAction(1), type: 'crm_offer_slots', target: 'CRM / расписание', notes: 'Предложить свободные окна' },
      { ...makeAction(2), type: 'crm_create_booking', target: 'CRM клиента', notes: 'Создать запись после подтверждения' },
    ],
  },
  save_result: {
    type: 'integration',
    label: 'Сохранение результата',
    triggers: [],
    answer: 'Сохраняю результат разговора и отправляю данные в подключенные системы.',
    listen_mode: 'off',
    actions: [
      { ...makeAction(1), type: 'google_doc_append', target: 'Google Doc клиента', notes: 'Записать summary' },
      { ...makeAction(2), type: 'http_request', target: 'Webhook', url: 'https://example.com/webhook', notes: 'Отправить данные во внешнюю систему' },
    ],
  },
  final: {
    type: 'finish',
    label: 'Финал',
    triggers: ['спасибо', 'до свидания'],
    answer: 'Спасибо за обращение. Если появятся вопросы, мы всегда на связи. Хорошего дня.',
    listen_mode: 'off',
    actions: [],
  },
};

const ACTION_OPTIONS = [
  ['kb_lookup', 'KB lookup'],
  ['ai_fallback', 'AI fallback'],
  ['crm_lookup', 'CRM lookup'],
  ['crm_create_lead', 'CRM create lead'],
  ['crm_offer_slots', 'CRM offer slots'],
  ['crm_create_booking', 'CRM create booking'],
  ['google_doc_append', 'Google Doc append'],
  ['http_request', 'HTTP request'],
  ['webhook', 'Webhook'],
  ['handoff', 'Handoff'],
];

function createBlockFromPreset(presetKey, index = 1) {
  const preset = BLOCK_PRESETS[presetKey];
  if (!preset) return makeBlock(index);
  return {
    id: `block_${Date.now()}_${index}`,
    next_id: '',
    ...preset,
    actions: (preset.actions || []).map((action, actionIndex) => ({
      ...action,
      id: `action_${Date.now()}_${index}_${actionIndex + 1}`,
    })),
  };
}

function blockTypeLabel(type) {
  const labels = {
    start: 'Старт',
    question: 'Вопрос',
    knowledge: 'База знаний',
    crm: 'CRM',
    booking: 'Запись',
    integration: 'Интеграция',
    finish: 'Финал',
    ai: 'AI',
    message: 'Сообщение',
    handoff: 'Перевод',
  };
  return labels[type] || type;
}

function isActionRelevantForType(blockType, actionType) {
  const map = {
    start: [],
    question: ['handoff'],
    knowledge: ['kb_lookup', 'ai_fallback'],
    crm: ['crm_lookup', 'crm_create_lead', 'crm_offer_slots'],
    booking: ['crm_offer_slots', 'crm_create_booking', 'crm_lookup'],
    integration: ['google_doc_append', 'http_request', 'webhook'],
    finish: [],
    ai: ['ai_fallback'],
    message: ['http_request', 'webhook'],
    handoff: ['handoff'],
  };
  return (map[blockType] || []).includes(actionType);
}

function suggestedActionsForType(blockType) {
  return ACTION_OPTIONS.filter(([value]) => isActionRelevantForType(blockType, value));
}

const BRANCH_TEMPLATES = [
  { key: 'default', label: 'Иначе', condition: 'default' },
  { key: 'booking', label: 'Если про запись', condition: 'contains:запис' },
  { key: 'price', label: 'Если про цену', condition: 'contains:цена' },
  { key: 'time', label: 'Если спрашивает когда', condition: 'contains:когда' },
  { key: 'reject', label: 'Если время не подошло', condition: 'contains:не подходит' },
  { key: 'question', label: 'Если есть ещё вопрос', condition: 'contains:вопрос' },
  { key: 'client_found', label: 'Если клиент найден', condition: 'context:client_found==true' },
  { key: 'appointment_found', label: 'Если запись найдена', condition: 'context:appointment_found==true' },
  { key: 'slot_confirmed', label: 'Если слот подтверждён', condition: 'context:slot_confirmed==true' },
  { key: 'kb_answer_found', label: 'Если ответ в БЗ найден', condition: 'context:kb_answer_found==true' },
  { key: 'lead_created', label: 'Если лид создан', condition: 'context:lead_created==true' },
];

const GUIDED_FLOW_STEPS = [
  { key: 'greeting', label: '1. Приветствие' },
  { key: 'crm_check', label: '2. Проверка CRM' },
  { key: 'consultation', label: '3. Консультация' },
  { key: 'booking', label: '4. Запись' },
  { key: 'save_result', label: '5. Сохранение' },
  { key: 'final', label: '6. Финал' },
];

function humanBranchLabel(condition) {
  const match = BRANCH_TEMPLATES.find((item) => item.condition === condition);
  return match ? match.label : condition || 'Переход';
}

function isGuidedPresetUsed(nodes, presetKey) {
  const preset = BLOCK_PRESETS[presetKey];
  if (!preset) return false;
  return nodes.some((node) => node.label === preset.label && node.type === preset.type);
}

function visibleFieldsForType(blockType) {
  return {
    showTriggers: !['integration', 'finish'].includes(blockType),
    showListenMode: blockType !== 'finish',
    showActions: !['start', 'finish'].includes(blockType),
    showBranches: blockType !== 'finish',
  };
}

function baseBookingTemplate() {
  return {
    nodes: [
      {
        id: 'greeting',
        type: 'start',
        label: 'Приветствие',
        triggers: ['алло', 'здравствуйте', 'добрый день', 'вопрос', 'запись'],
        answer: 'Здравствуйте. Я виртуальный администратор. Подскажите, пожалуйста, по какому вопросу вы звоните?',
        next_id: '',
        listen_mode: 'after',
        actions: [],
      },
      {
        id: 'crm_check',
        type: 'crm',
        label: 'Проверка клиента и записи',
        triggers: ['когда я записан', 'моя запись', 'проверить запись', 'я уже записан'],
        answer: 'Сейчас проверю вашу карточку в CRM и посмотрю, есть ли у вас действующая запись.',
        next_id: 'finish',
        listen_mode: 'off',
        actions: [
          { id: 'act_crm_lookup', type: 'crm_lookup', method: 'POST', url: '', target: 'CRM клиента', notes: 'Поиск клиента по номеру и его записей' },
        ],
      },
      {
        id: 'consultation',
        type: 'knowledge',
        label: 'Консультация и подбор услуги',
        triggers: ['цена', 'стоимость', 'услуга', 'процедура', 'что входит'],
        answer: 'Сейчас коротко подскажу по базе знаний. Если точного ответа там не будет, я уточню вопрос и помогу подобрать услугу.',
        next_id: 'booking_request',
        listen_mode: 'after',
        actions: [
          { id: 'act_kb', type: 'kb_lookup', method: 'POST', url: '', target: 'Markdown knowledge base', notes: 'Ищем прямой ответ в БЗ' },
          { id: 'act_ai', type: 'ai_fallback', method: 'POST', url: '', target: 'LLM', notes: 'Использовать БЗ как контекст' },
        ],
      },
      {
        id: 'booking_request',
        type: 'question',
        label: 'Запрос на запись',
        triggers: ['хочу записаться', 'записаться', 'нужно записаться'],
        answer: 'Подскажите, пожалуйста, на какую процедуру вы хотите записаться и есть ли предпочтения по дате или времени?',
        next_id: 'slot_offer',
        listen_mode: 'after',
        actions: [],
      },
      {
        id: 'slot_offer',
        type: 'crm',
        label: 'Предложение свободных окон',
        triggers: ['время', 'окошко', 'когда можно'],
        answer: 'Сейчас посмотрю свободные окошки и предложу удобные варианты. Если время не подойдёт, сразу подберу другие.',
        next_id: 'save_result',
        listen_mode: 'after',
        actions: [
          { id: 'act_slots', type: 'crm_offer_slots', method: 'POST', url: '', target: 'CRM / расписание', notes: 'Получить доступные интервалы' },
          { id: 'act_booking', type: 'crm_create_booking', method: 'POST', url: '', target: 'CRM клиента', notes: 'Создать запись только после согласия клиента' },
        ],
      },
      {
        id: 'save_result',
        type: 'integration',
        label: 'Сохранение результата',
        triggers: [],
        answer: 'Сохраняю результат разговора и после этого уточню, остались ли у вас ещё вопросы.',
        next_id: 'final_questions',
        listen_mode: 'off',
        actions: [
          { id: 'act_doc', type: 'google_doc_append', method: 'POST', url: '', target: 'Google Doc клиента', notes: 'Сохранить результат разговора' },
          { id: 'act_http', type: 'http_request', method: 'POST', url: 'https://example.com/webhook', target: 'Webhook', notes: 'Отправить summary во внешнюю систему' },
        ],
      },
      {
        id: 'final_questions',
        type: 'question',
        label: 'Финальные вопросы',
        triggers: ['ещё вопрос', 'есть вопрос'],
        answer: 'Подскажите, остались ли у вас ещё вопросы? Если да, я постараюсь помочь по базе знаний.',
        next_id: 'finish',
        listen_mode: 'after',
        actions: [],
      },
      {
        id: 'finish',
        type: 'finish',
        label: 'Завершение',
        triggers: ['нет вопросов', 'спасибо', 'до свидания'],
        answer: 'Спасибо за обращение. Вы записаны на согласованное время. Хорошего дня, до свидания.',
        next_id: '',
        actions: [],
      },
    ],
    edges: [
      { id: 'edge_greeting_crm', from: 'greeting', to: 'crm_check', label: 'contains:когда', condition: 'contains:когда' },
      { id: 'edge_greeting_consult', from: 'greeting', to: 'consultation', label: 'contains:цена', condition: 'contains:цена' },
      { id: 'edge_greeting_booking', from: 'greeting', to: 'booking_request', label: 'default', condition: 'default' },
      { id: 'edge_consult_booking', from: 'consultation', to: 'booking_request', label: 'default', condition: 'default' },
      { id: 'edge_slots_retry', from: 'slot_offer', to: 'slot_offer', label: 'contains:не подходит', condition: 'contains:не подходит' },
      { id: 'edge_final_kb', from: 'final_questions', to: 'consultation', label: 'contains:вопрос', condition: 'contains:вопрос' },
      { id: 'edge_final_finish', from: 'final_questions', to: 'finish', label: 'default', condition: 'default' },
    ],
  };
}

function normalizeScript(scriptJson) {
  const script = scriptJson && typeof scriptJson === 'object' ? scriptJson : {};
  const rawNodes = Array.isArray(script.nodes) ? script.nodes : [];
  const rawEdges = Array.isArray(script.edges) ? script.edges : [];

  const nodes = rawNodes.length
    ? rawNodes.map((node, index) => ({
        id: String(node.id || `block_${index + 1}`),
        type: node.type || (index === 0 ? 'start' : 'message'),
        label: node.label || node.answer || `Блок ${index + 1}`,
        triggers: Array.isArray(node.triggers) ? node.triggers : [],
        answer: node.answer || node.message || '',
        next_id: node.next_id || '',
        listen_mode: node.listen_mode || 'off',
        actions: Array.isArray(node.actions) ? node.actions : [],
      }))
    : [makeBlock(1)];

  const edges = rawEdges.map((edge, index) => ({
    id: String(edge.id || `edge_${index + 1}`),
        from: String(edge.from || ''),
        to: String(edge.to || ''),
        label: edge.label || '',
        condition: edge.condition || '',
      }));

  return { nodes, edges };
}

function serializeScript(nodes, edges) {
  return {
    version: 2,
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.type,
      label: node.label,
      triggers: node.triggers.filter(Boolean),
      answer: node.answer,
      next_id: node.next_id || null,
      listen_mode: node.listen_mode || 'off',
      actions: (node.actions || []).map((action) => ({
        id: action.id,
        type: action.type,
        method: action.method,
        url: action.url,
        target: action.target,
        notes: action.notes,
      })),
    })),
    edges: edges
      .filter((edge) => edge.from && edge.to)
      .map((edge) => ({
        id: edge.id,
        from: edge.from,
        to: edge.to,
        label: edge.label,
        condition: edge.condition,
      })),
  };
}

async function apiFetch(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  const text = await response.text();
  const json = text ? JSON.parse(text) : null;
  if (!response.ok) {
    throw new Error(json?.detail || `Request failed: ${response.status}`);
  }
  return json;
}

function App() {
  const [token, setToken] = useState(() => getStoredValue('token'));
  const [role, setRole] = useState(() => getStoredValue('role'));
  const [view, setView] = useState('');
  const [data, setData] = useState({
    '/dashboard': null,
    '/scenarios': [],
    '/calls': [],
    '/analytics': null,
    '/sip-trunks': [],
    '/crm': [],
    '/dev/tenants': [],
    '/me': null,
    '/ops/runtime': null,
  });
  const [log, setLog] = useState([]);
  const [error, setError] = useState('');

  async function login(email, password) {
    try {
      setError('');
      const body = new URLSearchParams({ username: email, password });
      const result = await apiFetch('/auth/login', { method: 'POST', body });
      setSession(result.access_token, result.role);
      setToken(result.access_token);
      setRole(result.role);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed');
    }
  }

  async function load(path) {
    if (!token) return;
    try {
      const result = await apiFetch(path, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setData((current) => ({ ...current, [path]: result }));
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to load ${path}`);
    }
  }

  useEffect(() => {
    if (!token) return;
    load('/me');
    load('/dashboard');
    load('/scenarios');
    load('/calls');
    load('/analytics');
    load('/sip-trunks');
    load('/crm');
    load('/ops/runtime');
    if (role === 'platform_admin') {
      load('/dev/tenants');
    }
  }, [token, role]);

  useEffect(() => {
    if (!role) return;
    setView(defaultViewForRole(role));
  }, [role]);

  function logout() {
    clearSession();
    setToken('');
    setRole('');
    setData({
      '/dashboard': null,
      '/scenarios': [],
      '/calls': [],
      '/analytics': null,
      '/sip-trunks': [],
      '/crm': [],
      '/dev/tenants': [],
      '/me': null,
      '/ops/runtime': null,
    });
    setLog([]);
    setError('');
  }

  if (!token) {
    return <Login onLogin={login} error={error} />;
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand-block">
          <span className="eyebrow">AI call center OS</span>
          <h1>{role === 'platform_admin' ? 'Elia Platform' : 'Elia Client'}</h1>
        </div>
        <p className="aside-label">{role === 'platform_admin' ? 'Кабинет платформы' : 'Кабинет клиента'}</p>
        {navItemsForRole(role).map((item) => (
          <Nav key={item.view} icon={item.icon} title={item.title} view={item.view} onSelect={setView} active={view === item.view} />
        ))}
        <button onClick={logout}>Выйти</button>
      </aside>

      <main className="workspace">
        <header className="workspace-header">
          <div>
            <b>{viewLabel(view)}</b>
            <p className="step-meta">Рабочая поверхность для сценариев, звонков, клиентов и runtime.</p>
          </div>
          <span className="status-chip"><Shield size={16} /> {roleLabel(role)}</span>
        </header>

        {error && <section><p>{error}</p></section>}
        {view === 'platform_dashboard' && (
          <PlatformDashboard
            data={data['/dashboard'] || {}}
            tenants={data['/dev/tenants'] || []}
            scenarios={data['/scenarios'] || []}
            me={data['/me']}
            runtime={data['/ops/runtime'] || {}}
          />
        )}
        {view === 'client_dashboard' && (
          <ClientDashboard
            data={data['/dashboard'] || {}}
            calls={data['/calls'] || []}
            scenarios={data['/scenarios'] || []}
            analytics={data['/analytics'] || {}}
            me={data['/me']}
            runtime={data['/ops/runtime'] || {}}
          />
        )}
        {view === 'client_scenarios' && (
          <Scenarios
            items={data['/scenarios']}
            token={token}
            reload={() => load('/scenarios')}
            setError={setError}
            allowCreate={role !== 'client_user'}
          />
        )}
        {view === 'client_calls' && (
          <Calls
            calls={data['/calls']}
            analytics={data['/analytics'] || {}}
            scenarios={data['/scenarios']}
            token={token}
            reload={() => load('/calls')}
            setError={setError}
          />
        )}
        {view === 'client_analytics' && <AnalyticsPage analytics={data['/analytics'] || {}} />}
        {view === 'client_integrations' && <Integrations crm={data['/crm']} sip={data['/sip-trunks']} />}
        {view === 'platform_clients' && (
          <PlatformClients tenants={data['/dev/tenants'] || []} calls={data['/calls'] || []} />
        )}
        {view === 'platform_scenarios' && role === 'platform_admin' && (
          <Dev
            token={token}
            tenants={data['/dev/tenants']}
            onTenantCreated={() => load('/dev/tenants')}
            setError={setError}
          />
        )}
        {view === 'platform_integrations' && <Integrations crm={data['/crm']} sip={data['/sip-trunks']} />}
        {view === 'client_support' && <ClientSupport />}
        {view === 'platform_support' && <PlatformSupport tenants={data['/dev/tenants'] || []} />}

        {role !== 'platform_admin' && (
          <Simulator log={log} scenarios={data['/scenarios']} setLog={setLog} setError={setError} />
        )}
      </main>
    </div>
  );
}

function Login({ onLogin, error }) {
  const [email, setEmail] = useState('dev@elia.local');
  const [password, setPassword] = useState('dev12345');

  return (
    <div className="login">
      <div>
        <h1>Elia AI Call Center</h1>
        <p>Мультиарендный сервис AI-звонков: платформа разработчика и кабинеты клиентов.</p>
        <input value={email} onChange={(event) => setEmail(event.target.value)} />
        <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} />
        <button onClick={() => onLogin(email, password)}>Войти</button>
        {error && <small>{error}</small>}
        <small>Demo: dev@elia.local/dev12345 или user@elia.local/user12345</small>
      </div>
    </div>
  );
}

function defaultViewForRole(role) {
  if (role === 'platform_admin') return 'platform_dashboard';
  return 'client_dashboard';
}

function roleLabel(role) {
  if (role === 'platform_admin') return 'Platform Admin';
  if (role === 'client_admin') return 'Client Admin';
  return 'Client User';
}

function viewLabel(view) {
  const labels = {
    platform_dashboard: 'Платформа',
    platform_clients: 'Клиенты',
    platform_scenarios: 'Сценарии клиентов',
    platform_integrations: 'Интеграции платформы',
    platform_support: 'Поддержка',
    client_dashboard: 'Обзор',
    client_calls: 'Диалоги и звонки',
    client_analytics: 'Аналитика',
    client_scenarios: 'Сценарии',
    client_integrations: 'Интеграции',
    client_support: 'Техподдержка',
  };
  return labels[view] || view;
}

function navItemsForRole(role) {
  if (role === 'platform_admin') {
    return [
      { view: 'platform_dashboard', title: 'Платформа', icon: <BarChart3 /> },
      { view: 'platform_clients', title: 'Клиенты', icon: <Phone /> },
      { view: 'platform_scenarios', title: 'Сценарии', icon: <Code2 /> },
      { view: 'platform_integrations', title: 'CRM/SIP', icon: <Database /> },
      { view: 'platform_support', title: 'Поддержка', icon: <Settings /> },
    ];
  }

  return [
    { view: 'client_dashboard', title: 'Обзор', icon: <BarChart3 /> },
    { view: 'client_calls', title: 'Звонки', icon: <Phone /> },
    { view: 'client_analytics', title: 'Аналитика', icon: <BarChart3 /> },
    { view: 'client_scenarios', title: 'Сценарии', icon: <Settings /> },
    { view: 'client_integrations', title: 'Интеграции', icon: <Database /> },
    { view: 'client_support', title: 'Поддержка', icon: <Code2 /> },
  ];
}

function Nav({ icon, title, view, onSelect, active }) {
  return <button className={`nav ${active ? 'nav-active' : ''}`} onClick={() => onSelect(view)}>{icon}{title}</button>;
}

function Card({ title, value, hint }) {
  return <div className="card metric-card"><p>{title}</p><h2>{value}</h2>{hint ? <small>{hint}</small> : null}</div>;
}

function StatusPill({ label, tone = 'neutral' }) {
  return <span className={`status-pill status-${tone}`}>{label}</span>;
}

function EmptyState({ icon, title, text, action }) {
  return (
    <section className="empty-state">
      <div className="empty-icon">{icon}</div>
      <h3>{title}</h3>
      <p>{text}</p>
      {action || null}
    </section>
  );
}

function ProgressBar({ value, max = 100, label }) {
  const width = Math.max(0, Math.min(100, max ? Math.round((value / max) * 100) : 0));
  return (
    <div className="progress-wrap">
      <div className="row">
        <b>{label}</b>
        <span>{width}%</span>
      </div>
      <div className="progress-rail">
        <div className="progress-bar" style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}

function OpsStrip({ runtime }) {
  return (
    <div className="ops-strip">
      <div><span>DB</span><b>{runtime?.database?.driver || '...'}</b></div>
      <div><span>Queue</span><b>{runtime?.jobs?.backend || '...'}</b></div>
      <div><span>Storage</span><b>{runtime?.storage?.backend || '...'}</b></div>
      <div><span>Secrets</span><b>{runtime?.secrets?.provider || '...'}</b></div>
    </div>
  );
}

function QuickWizard() {
  const steps = [
    { icon: <Users size={16} />, title: '1. Подключи клиента', text: 'Создай tenant, выдай доступ и план.' },
    { icon: <Workflow size={16} />, title: '2. Собери сценарий', text: 'Шаблон приветствия, CRM, запись, финал.' },
    { icon: <Database size={16} />, title: '3. Включи CRM и БЗ', text: 'Подтягивай знания, статусы и историю клиента.' },
    { icon: <Phone size={16} />, title: '4. Привяжи номер', text: 'Маршрут, trunk и тест звонка в пару кликов.' },
  ];
  return (
    <section className="wizard-panel">
      <div className="row">
        <div>
          <h3>Быстрый запуск клиента за 5 минут</h3>
          <p className="step-meta">Без хаоса в настройках: идём от кабинета к сценарию, потом к интеграциям и номеру.</p>
        </div>
        <StatusPill label="Wizard" tone="success" />
      </div>
      <div className="wizard-grid">
        {steps.map((step) => (
          <div className="wizard-step" key={step.title}>
            <div className="wizard-step-head">{step.icon}<b>{step.title}</b></div>
            <p>{step.text}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

function PlatformDashboard({ data, tenants, scenarios, me, runtime }) {
  const activeClients = tenants.filter((tenant) => tenant.is_active !== false).length;
  return (
    <>
      <section className="hero-panel">
        <div className="hero-copy">
          <span className="eyebrow">Control room</span>
          <h2>Платформа разработчика</h2>
          <p>Один рабочий центр для клиентов, интеграций, runtime, сценариев и качества сервиса.</p>
          <div className="inline">
            <StatusPill label={`${activeClients} активных клиентов`} tone="success" />
            <StatusPill label={`${scenarios.length} сценариев в работе`} tone="neutral" />
            <StatusPill label={me?.email || '...'} tone="neutral" />
          </div>
        </div>
        <div className="hero-side">
          <div className="spotlight-card">
            <Sparkles size={18} />
            <b>Production scaffold готов</b>
            <p>Postgres, jobs, storage, monitoring, secrets и audit уже заведены в runtime.</p>
          </div>
        </div>
      </section>
      <OpsStrip runtime={runtime} />
      <section className="grid">
        <Card title="Все звонки" value={data.calls_total ?? 0} hint="Суммарно по платформе" />
        <Card title="Успешные" value={data.calls_completed ?? 0} hint="Завершённые без ошибок" />
        <Card title="Все сценарии" value={data.scenarios ?? 0} hint="Черновики и прод версии" />
      </section>
      <QuickWizard />
      <section className="grid grid-2">
        <div className="card panel-card">
          <div className="row"><h3>Подключения платформы</h3><Activity size={18} /></div>
          <ProgressBar label="Набор production stack" value={5} max={6} />
          <p className="step-meta">Осталось только подключить реальные внешние провайдеры и регламенты деплоя.</p>
        </div>
        <div className="card panel-card">
          <div className="row"><h3>Последние аудиты</h3><Shield size={18} /></div>
          {(runtime.audit || []).length ? runtime.audit.map((item) => (
            <div className="row compact-row" key={item.id}>
              <b>{item.action}</b>
              <span>{item.status}</span>
            </div>
          )) : <p className="step-meta">Логов пока нет.</p>}
        </div>
      </section>
    </>
  );
}

function ClientDashboard({ data, calls, scenarios, analytics, me, runtime }) {
  const spentMinutes = calls.length * 2;
  const failed = Math.max(calls.length - (data.calls_completed ?? 0), 0);
  const conversion = analytics?.totals?.conversion_to_booking ?? 0;

  return (
    <>
      <section className="hero-panel">
        <div className="hero-copy">
          <span className="eyebrow">Client workspace</span>
          <h2>Кабинет клиента</h2>
          <p>Сразу видно записи, конверсию, качество звонков, загрузку и готовность сценариев к продакшену.</p>
          <div className="inline">
            <StatusPill label={`${conversion}% конверсия`} tone={conversion >= 50 ? 'success' : 'warning'} />
            <StatusPill label={`${failed} проблемных звонков`} tone={failed ? 'danger' : 'success'} />
            <StatusPill label={me?.email || '...'} tone="neutral" />
          </div>
        </div>
        <div className="hero-side">
          <div className="spotlight-card">
            <Bot size={18} />
            <b>AI runtime</b>
            <p>{runtime?.jobs?.backend || 'inline'} jobs, {runtime?.storage?.backend || 'local'} storage, аудируемые действия.</p>
          </div>
        </div>
      </section>
      <section className="grid">
        <Card title="Диалогов всего" value={data.calls_total ?? 0} hint="Все обработанные обращения" />
        <Card title="Удачных диалогов" value={data.calls_completed ?? 0} hint="Дошли до финального исхода" />
        <Card title="Неудачных" value={failed} hint="Нужны правки сценария или интеграций" />
      </section>
      <section className="grid grid-2">
        <div className="card panel-card">
          <div className="row"><h3>Онбординг клиента</h3><ArrowRight size={18} /></div>
          <div className="onboarding-list">
            <div className="onboarding-item"><CheckCircle2 size={16} /> Личный кабинет и роли</div>
            <div className="onboarding-item"><CheckCircle2 size={16} /> Сценарий и база знаний</div>
            <div className="onboarding-item"><Clock3 size={16} /> CRM, SIP и маршруты</div>
            <div className="onboarding-item"><CalendarDays size={16} /> Тест записи и подтверждения</div>
          </div>
          <ProgressBar label="Готовность запуска" value={Math.min(100, 30 + scenarios.length * 20 + calls.length * 10)} />
        </div>
        <div className="card panel-card">
          <div className="row"><h3>Пакет и нагрузка</h3><BarChart3 size={18} /></div>
          <div className="grid mini-grid">
            <Card title="Сценариев" value={scenarios.length} />
            <Card title="Минут потрачено" value={spentMinutes} />
            <Card title="Конверсия в запись" value={`${conversion}%`} />
          </div>
        </div>
      </section>
    </>
  );
}

function Scenarios({ items, token, reload, setError, allowCreate }) {
  const [name, setName] = useState('Новый сценарий');
  const [knowledgeBase, setKnowledgeBase] = useState('');
  const [script, setScript] = useState('{"nodes":[]}');

  async function save() {
    try {
      setError('');
      await apiFetch('/scenarios', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          knowledge_base: knowledgeBase,
          script_json: JSON.parse(script),
          system_prompt: 'Ты AI оператор. Отвечай быстро.',
          mode: 'hybrid',
        }),
      });
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scenario save failed');
    }
  }

  return (
    <section className="panel-stack">
      <div className="row">
        <div>
          <h2>Сценарии и база знаний</h2>
          <p className="step-meta">Сверху быстрый вход, снизу список активных сценариев клиента.</p>
        </div>
        <StatusPill label={`${items.length} сценариев`} tone="neutral" />
      </div>
      <div className="wizard-grid scenario-shortcuts">
        <div className="wizard-step">
          <div className="wizard-step-head"><Workflow size={16} /><b>Мастер записи</b></div>
          <p>Приветствие, CRM, подбор времени, подтверждение.</p>
        </div>
        <div className="wizard-step">
          <div className="wizard-step-head"><Bot size={16} /><b>AI консультация</b></div>
          <p>База знаний, нейросеть, развилки и handoff.</p>
        </div>
        <div className="wizard-step">
          <div className="wizard-step-head"><Database size={16} /><b>Интеграционный поток</b></div>
          <p>HTTP, Google Docs, CRM и запись статусов.</p>
        </div>
      </div>
      {allowCreate ? (
        <div className="editor card panel-card">
          <input value={name} onChange={(event) => setName(event.target.value)} />
          <textarea placeholder="База знаний" value={knowledgeBase} onChange={(event) => setKnowledgeBase(event.target.value)} />
          <textarea value={script} onChange={(event) => setScript(event.target.value)} />
          <button onClick={save}>Создать сценарий</button>
        </div>
      ) : (
        <EmptyState
          icon={<Shield size={18} />}
          title="Режим просмотра"
          text="У тебя доступ только на просмотр сценариев. Для изменений обратись к администратору клиента."
        />
      )}
      {items.length ? items.map((item) => (
        <div className="row scenario-list-row" key={item.id}>
          <div>
            <b>{item.name}</b>
            <p className="step-meta">{item.mode} · knowledge base: {(item.knowledge_base || '').length} chars</p>
          </div>
          <StatusPill label={item.mode} tone="neutral" />
        </div>
      )) : (
        <EmptyState
          icon={<Sparkles size={18} />}
          title="Пока нет сценариев"
          text="Создай первый сценарий через быстрый мастер и сразу проверь его в тесте диалога."
        />
      )}
    </section>
  );
}

function Calls({ calls, scenarios, token, reload, setError }) {
  const [phone, setPhone] = useState('+79990000000');
  const [scenarioId, setScenarioId] = useState('');
  const [selectedCall, setSelectedCall] = useState(null);
  const [loadingCallId, setLoadingCallId] = useState(null);

  async function call() {
    try {
      const selectedId = Number(scenarioId || scenarios[0]?.id);
      if (!selectedId) throw new Error('Нет доступного сценария для звонка');
      setError('');
      await apiFetch('/calls/outbound', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, scenario_id: selectedId }),
      });
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Call start failed');
    }
  }

  async function openCall(callId) {
    try {
      setLoadingCallId(callId);
      const detail = await apiFetch(`/calls/${callId}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setSelectedCall(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Call detail load failed');
    } finally {
      setLoadingCallId(null);
    }
  }

  return (
    <>
    <section>
      <h2>Звонки и диалоги</h2>
      <div className="inline">
        <input value={phone} onChange={(event) => setPhone(event.target.value)} />
        <select value={scenarioId} onChange={(event) => setScenarioId(event.target.value)}>
          <option value="">Выбери сценарий</option>
          {scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.name}</option>)}
        </select>
        <button onClick={call}>Запустить mock-звонок</button>
      </div>
      {calls.map((callItem) => (
        <div className="row" key={callItem.id}>
          <b>{callItem.phone}</b>
          <span>{callItem.status}</span>
          <small>{callItem.created_at}</small>
          <button className="ghost" onClick={() => openCall(callItem.id)}>
            {loadingCallId === callItem.id ? 'Загрузка...' : 'Детали'}
          </button>
        </div>
      ))}
    </section>
    {selectedCall && <CallDetail detail={selectedCall} />}
    </>
  );
}

function CallDetail({ detail }) {
  return (
    <section>
      <h2>Карточка звонка</h2>
      <div className="grid">
        <Card title="Номер клиента" value={detail.phone || '-'} />
        <Card title="Исход разговора" value={detail.outcome || '-'} />
        <Card title="Выбранная услуга" value={detail.service_name || '-'} />
      </div>
      <div className="grid">
        <Card title="Статус звонка" value={detail.status || '-'} />
        <Card title="Статус лида" value={detail.lead_status || '-'} />
        <Card title="Запись" value={detail.appointment?.status || 'not_confirmed'} />
      </div>
      <section>
        <h3>Summary</h3>
        <p>{detail.summary || 'Нет summary'}</p>
      </section>
      <section>
        <h3>Transcript</h3>
        <pre>{detail.transcript || 'Нет transcript'}</pre>
      </section>
      <section>
        <h3>Ошибки</h3>
        <p>{detail.error || 'Ошибок не зафиксировано'}</p>
      </section>
      <section>
        <h3>Действия по CRM</h3>
        {detail.crm_actions?.map((action, index) => <div className="row" key={`${action}-${index}`}><span>{action}</span></div>)}
      </section>
    </section>
  );
}

function AnalyticsPage({ analytics }) {
  const totals = analytics?.totals || {};
  return (
    <>
      <section className="hero-panel compact-hero">
        <h2>Реальная аналитика</h2>
        <p>Конверсия в запись, отмены, неуспешные сценарии, причины потерь, услуги и нагрузка по времени.</p>
      </section>
      <section className="grid">
        <Card title="Конверсия в запись" value={`${totals.conversion_to_booking ?? 0}%`} />
        <Card title="Отмены" value={totals.canceled ?? 0} />
        <Card title="Неуспешные" value={totals.failed ?? 0} />
      </section>
      <section className="grid">
        <Card title="Всего звонков" value={totals.calls_total ?? 0} />
        <Card title="Записей" value={totals.booked ?? 0} />
        <Card title="Потери" value={(totals.calls_total ?? 0) - (totals.booked ?? 0)} />
      </section>
      <section className="card panel-card">
        <h3>Причины потерь</h3>
        {(analytics.loss_reasons || []).map((item) => <div className="row" key={item.reason}><b>{item.reason}</b><span>{item.count}</span></div>)}
      </section>
      <section className="card panel-card">
        <h3>Аналитика по услугам</h3>
        {(analytics.services || []).map((item) => <div className="row" key={item.service}><b>{item.service}</b><span>{item.count}</span></div>)}
      </section>
      <section className="card panel-card">
        <h3>Аналитика по сценариям</h3>
        {(analytics.scenarios || []).map((item) => <div className="row" key={item.scenario}><b>{item.scenario}</b><span>{item.count}</span></div>)}
      </section>
      <section className="card panel-card">
        <h3>Нагрузка по времени</h3>
        {(analytics.load_by_hour || []).map((item) => <div className="row" key={item.hour}><b>{item.hour}</b><span>{item.count}</span></div>)}
      </section>
      <section className="card panel-card">
        <h3>Нагрузка по дням</h3>
        {(analytics.load_by_day || []).map((item) => <div className="row" key={item.day}><b>{item.day}</b><span>{item.count}</span></div>)}
      </section>
    </>
  );
}

function Integrations({ sip, crm }) {
  const total = sip.length + crm.length;
  return (
    <section className="panel-stack">
      <div className="row">
        <div>
          <h2>Интеграции</h2>
          <p>SIP-транки, CRM-коннекторы и mapping данных. API уже готов, форму можно расширять под YCLIENTS, amo, Bitrix и webhook.</p>
        </div>
        <StatusPill label={`${total} подключений`} tone={total ? 'success' : 'warning'} />
      </div>
      <div className="grid">
        <Card title="SIP trunks" value={sip.length} />
        <Card title="CRM" value={crm.length} />
      </div>
      {!total && (
        <EmptyState
          icon={<Database size={18} />}
          title="Интеграции ещё не подключены"
          text="Следующий шаг после сценария: связать CRM клиента, SIP trunk и маршрут входящих звонков."
        />
      )}
    </section>
  );
}

function PlatformClients({ tenants, calls }) {
  if (!tenants.length) {
    return <EmptyState icon={<Users size={18} />} title="Нет клиентов" text="Создай первый tenant и выдай ему доступ в пару шагов." />;
  }
  return (
    <section>
      <h2>Клиенты платформы</h2>
      <p>Единый список tenant’ов, их объём звонков и состояние подключений.</p>
      {tenants.map((tenant) => {
        const tenantCalls = calls.filter((call) => call.tenant_id === tenant.id);
        return (
          <div className="row" key={tenant.id}>
            <b>{tenant.name}</b>
            <span>Звонков: {tenantCalls.length}</span>
          </div>
        );
      })}
    </section>
  );
}

function Dev({ token, tenants, onTenantCreated, setError }) {
  const [tenantName, setTenantName] = useState(`Client ${Date.now()}`);
  const [selectedTenantId, setSelectedTenantId] = useState('');
  const [tenantScenarios, setTenantScenarios] = useState([]);
  const [scenarioVersions, setScenarioVersions] = useState([]);
  const [scenarioId, setScenarioId] = useState(null);
  const [scenarioName, setScenarioName] = useState('Диалог записи');
  const [mode, setMode] = useState('hybrid');
  const [systemPrompt, setSystemPrompt] = useState('Ты AI-оператор клиента. Веди диалог по утвержденным блокам и кратко собирай данные.');
  const [knowledgeBase, setKnowledgeBase] = useState('');
  const [versionChangelog, setVersionChangelog] = useState('');
  const [nodes, setNodes] = useState([makeBlock(1)]);
  const [edges, setEdges] = useState([]);
  const [showJsonPreview, setShowJsonPreview] = useState(false);

  async function createTenant() {
    try {
      setError('');
      const created = await apiFetch('/dev/tenants', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: tenantName }),
      });
      setSelectedTenantId(String(created.id));
      onTenantCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Tenant create failed');
    }
  }

  async function loadScenarios(tenantId) {
    if (!tenantId) return;
    try {
      const items = await apiFetch(`/dev/scenarios?tenant_id=${tenantId}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setTenantScenarios(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load tenant scenarios');
    }
  }

  async function loadVersions(nextScenarioId) {
    if (!nextScenarioId) {
      setScenarioVersions([]);
      return;
    }
    try {
      const versions = await apiFetch(`/scenarios/${nextScenarioId}/versions`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setScenarioVersions(versions);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load scenario versions');
    }
  }

  useEffect(() => {
    if (!selectedTenantId && tenants[0]?.id) {
      setSelectedTenantId(String(tenants[0].id));
    }
  }, [tenants, selectedTenantId]);

  useEffect(() => {
    if (selectedTenantId) {
      loadScenarios(selectedTenantId);
    }
  }, [selectedTenantId]);

  function resetEditor() {
    setScenarioId(null);
    setScenarioVersions([]);
    setVersionChangelog('');
    setScenarioName('Диалог записи');
    setMode('hybrid');
    setSystemPrompt('Ты AI-оператор клиента. Веди диалог по утвержденным блокам и кратко собирай данные.');
    setKnowledgeBase('');
    setNodes([makeBlock(1)]);
    setEdges([]);
  }

  function loadBaseTemplate() {
    const template = baseBookingTemplate();
    setScenarioId(null);
    setScenarioName('Базовый сценарий записи и консультации');
    setMode('hybrid');
    setSystemPrompt('Ты AI-оператор клиента. Приветствуй клиента, проверяй CRM, отвечай по базе знаний, при отсутствии точного ответа подключай нейросеть, предлагай запись и фиксируй результат.');
    setKnowledgeBase('# База знаний\n\nСюда можно загрузить markdown-файлы услуг, цен, процедур, FAQ и правил записи.');
    setNodes(template.nodes);
    setEdges(template.edges);
    setScenarioVersions([]);
  }

  function loadScenario(scenario) {
    const script = normalizeScript(scenario.script_json);
    setScenarioId(scenario.id);
    setScenarioName(scenario.name);
    setMode(scenario.mode || 'hybrid');
    setSystemPrompt(scenario.system_prompt || '');
    setKnowledgeBase(scenario.knowledge_base || '');
    setNodes(script.nodes);
    setEdges(script.edges);
    loadVersions(scenario.id);
  }

  function updateNode(nodeId, field, value) {
    setNodes((current) => current.map((node) => (node.id === nodeId ? { ...node, [field]: value } : node)));
  }

  function updateNodeTriggers(nodeId, value) {
    updateNode(nodeId, 'triggers', value.split(',').map((item) => item.trim()).filter(Boolean));
  }

  function addBlock(presetKey = null) {
    setNodes((current) => [
      ...current,
      presetKey ? createBlockFromPreset(presetKey, current.length + 1) : makeBlock(current.length + 1),
    ]);
  }

  function removeBlock(nodeId) {
    setNodes((current) => current.filter((node) => node.id !== nodeId));
    setEdges((current) => current.filter((edge) => edge.from !== nodeId && edge.to !== nodeId));
  }

  function addEdge() {
    setEdges((current) => [...current, { id: `edge_${Date.now()}_${current.length + 1}`, from: nodes[0]?.id || '', to: '', label: '', condition: 'default' }]);
  }

  function updateEdge(edgeId, field, value) {
    setEdges((current) => current.map((edge) => (edge.id === edgeId ? { ...edge, [field]: value } : edge)));
  }

  function removeEdge(edgeId) {
    setEdges((current) => current.filter((edge) => edge.id !== edgeId));
  }

  function nodeBranches(nodeId) {
    return edges.filter((edge) => edge.from === nodeId);
  }

  function addBranch(nodeId, templateKey = 'default') {
    const template = BRANCH_TEMPLATES.find((item) => item.key === templateKey) || BRANCH_TEMPLATES[0];
    setEdges((current) => [
      ...current,
      {
        id: `edge_${Date.now()}_${current.length + 1}`,
        from: nodeId,
        to: '',
        label: template.label,
        condition: template.condition,
      },
    ]);
  }

  function updateBranch(edgeId, field, value) {
    updateEdge(edgeId, field, value);
  }

  function addAction(nodeId) {
    setNodes((current) =>
      current.map((node) =>
        node.id === nodeId ? { ...node, actions: [...(node.actions || []), makeAction((node.actions || []).length + 1)] } : node
      )
    );
  }

  function updateAction(nodeId, actionId, field, value) {
    setNodes((current) =>
      current.map((node) =>
        node.id === nodeId
          ? {
              ...node,
              actions: (node.actions || []).map((action) => (action.id === actionId ? { ...action, [field]: value } : action)),
            }
          : node
      )
    );
  }

  function applyPresetToNode(nodeId, presetKey) {
    setNodes((current) =>
      current.map((node, index) =>
        node.id === nodeId
          ? {
              ...node,
              ...createBlockFromPreset(presetKey, index + 1),
              id: node.id,
              next_id: node.next_id,
            }
          : node
      )
    );
  }

  function suggestedActionType(nodeType) {
    const first = suggestedActionsForType(nodeType)[0];
    return first ? first[0] : 'http_request';
  }

  function addSuggestedAction(nodeId, nodeType) {
    setNodes((current) =>
      current.map((node) =>
        node.id === nodeId
          ? {
              ...node,
              actions: [
                ...(node.actions || []),
                { ...makeAction((node.actions || []).length + 1), type: suggestedActionType(nodeType) },
              ],
            }
          : node
      )
    );
  }

  function removeAction(nodeId, actionId) {
    setNodes((current) =>
      current.map((node) =>
        node.id === nodeId ? { ...node, actions: (node.actions || []).filter((action) => action.id !== actionId) } : node
      )
    );
  }

  async function saveScenario() {
    if (!selectedTenantId) {
      setError('Сначала выбери кабинет клиента');
      return;
    }

    try {
      setError('');
      const payload = {
        tenant_id: Number(selectedTenantId),
        name: scenarioName,
        mode,
        system_prompt: systemPrompt,
        knowledge_base: knowledgeBase,
        tools_json: {},
        script_json: serializeScript(nodes, edges),
      };

      if (scenarioId) {
        await apiFetch(`/dev/scenarios/${scenarioId}`, {
          method: 'PUT',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
      } else {
        const created = await apiFetch('/dev/scenarios', {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        setScenarioId(created.id);
        await loadVersions(created.id);
      }

      loadScenarios(selectedTenantId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scenario save failed');
    }
  }

  async function publishScenario() {
    if (!scenarioId) {
      setError('Сначала сохрани сценарий');
      return;
    }
    try {
      await apiFetch(`/scenarios/${scenarioId}/versions/publish`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ changelog: versionChangelog }),
      });
      await loadVersions(scenarioId);
      setVersionChangelog('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Publish failed');
    }
  }

  async function archiveVersion(versionId) {
    try {
      await apiFetch(`/scenarios/versions/${versionId}/archive`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      await loadVersions(scenarioId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Archive failed');
    }
  }

  async function rollbackVersion(versionId) {
    try {
      await apiFetch(`/scenarios/versions/${versionId}/rollback`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ changelog: versionChangelog || 'Rollback from UI' }),
      });
      await loadScenarios(selectedTenantId);
      await loadVersions(scenarioId);
      setVersionChangelog('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Rollback failed');
    }
  }

  return (
    <section>
      <h2>Dev режим</h2>
      <p>Здесь разработчик собирает сценарии клиентов из блоков: триггеры, ответы, переходы и цепочки реплик.</p>

      <div className="editor">
        <h3>Кабинеты клиентов</h3>
        <div className="inline">
          <input value={tenantName} onChange={(event) => setTenantName(event.target.value)} placeholder="Название клиента" />
          <button onClick={createTenant}>Создать кабинет</button>
        </div>
        <select value={selectedTenantId} onChange={(event) => setSelectedTenantId(event.target.value)}>
          <option value="">Выбери кабинет</option>
          {tenants.map((tenant) => <option key={tenant.id} value={tenant.id}>{tenant.name}</option>)}
        </select>
      </div>

      <div className="grid">
          <div className="card">
            <p>Сценарии клиента</p>
            <div className="editor">
              <button onClick={resetEditor}>Новый сценарий</button>
              <button onClick={loadBaseTemplate}>Загрузить базовый шаблон</button>
              {tenantScenarios.map((scenario) => (
                <button key={scenario.id} className="ghost" onClick={() => loadScenario(scenario)}>
                  {scenario.name}
              </button>
            ))}
          </div>
        </div>

        <div className="card">
          <p>Настройки сценария</p>
          <div className="editor">
            <input value={scenarioName} onChange={(event) => setScenarioName(event.target.value)} placeholder="Название сценария" />
            <select value={mode} onChange={(event) => setMode(event.target.value)}>
              <option value="script">script</option>
              <option value="hybrid">hybrid</option>
              <option value="ai">ai</option>
            </select>
            <textarea value={systemPrompt} onChange={(event) => setSystemPrompt(event.target.value)} placeholder="System prompt" />
            <textarea value={knowledgeBase} onChange={(event) => setKnowledgeBase(event.target.value)} placeholder="База знаний клиента" />
            <button onClick={saveScenario}>{scenarioId ? 'Обновить сценарий' : 'Сохранить сценарий'}</button>
            <textarea value={versionChangelog} onChange={(event) => setVersionChangelog(event.target.value)} placeholder="Changelog версии: что изменилось" />
            <button className="ghost" onClick={publishScenario}>Опубликовать версию</button>
          </div>
        </div>
      </div>

      <section>
        <h3>Версии сценария</h3>
        {scenarioVersions.map((version) => (
          <div className="row" key={version.id}>
            <b>v{version.version_number}</b>
            <span>{version.status}</span>
            <small>{version.changelog || 'Без changelog'}</small>
            <button className="ghost" onClick={() => rollbackVersion(version.id)}>Rollback</button>
            {version.status !== 'archived' && <button className="ghost" onClick={() => archiveVersion(version.id)}>Archive</button>}
          </div>
        ))}
      </section>

      <section>
        <div className="row">
          <h3>Блоки диалога</h3>
          <button onClick={() => addBlock()}>Пустой блок</button>
        </div>
        <div className="card">
          <p>Guided сценарий</p>
          <div className="inline">
            {GUIDED_FLOW_STEPS.map((step) => (
              <button
                key={step.key}
                className="ghost"
                onClick={() => addBlock(step.key)}
                disabled={isGuidedPresetUsed(nodes, step.key)}
              >
                {step.label}
              </button>
            ))}
          </div>
          <p className="step-meta">Собери сценарий по шагам: приветствие, CRM, консультация, запись, сохранение, финал. Лишние поля для каждого шага скрываются автоматически.</p>
        </div>
        {nodes.map((node, index) => (
          <div className="card scenario-step" key={node.id}>
            <div className="row">
              <div>
                <b>{index + 1}. {node.label || `Блок ${index + 1}`}</b>
                <p className="step-meta">{blockTypeLabel(node.type)}</p>
              </div>
              <button className="ghost" onClick={() => removeBlock(node.id)}>Удалить</button>
            </div>
            <div className="editor">
              {(() => {
                const visible = visibleFieldsForType(node.type);
                return (
                  <>
              <div className="step-grid">
                <input value={node.label} onChange={(event) => updateNode(node.id, 'label', event.target.value)} placeholder="Название шага" />
                <select value={node.type} onChange={(event) => updateNode(node.id, 'type', event.target.value)}>
                  <option value="start">Старт</option>
                  <option value="question">Вопрос</option>
                  <option value="knowledge">База знаний</option>
                  <option value="crm">CRM</option>
                  <option value="booking">Запись</option>
                  <option value="integration">Интеграция</option>
                  <option value="finish">Финал</option>
                  <option value="ai">AI</option>
                  <option value="message">Сообщение</option>
                  <option value="handoff">Перевод</option>
                </select>
              </div>
              <div className="inline">
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'greeting')}>Шаблон: приветствие</button>
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'crm_check')}>Шаблон: CRM</button>
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'consultation')}>Шаблон: консультация</button>
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'booking')}>Шаблон: запись</button>
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'save_result')}>Шаблон: сохранение</button>
                <button className="ghost" onClick={() => applyPresetToNode(node.id, 'final')}>Шаблон: финал</button>
              </div>
              {visible.showTriggers && (
                <input
                  value={node.triggers.join(', ')}
                  onChange={(event) => updateNodeTriggers(node.id, event.target.value)}
                  placeholder="Когда робот идёт в этот шаг: триггеры через запятую"
                />
              )}
              <textarea value={node.answer} onChange={(event) => updateNode(node.id, 'answer', event.target.value)} placeholder="Что говорит бот в этом шаге" />
              {visible.showListenMode && (
                <select value={node.listen_mode || 'off'} onChange={(event) => updateNode(node.id, 'listen_mode', event.target.value)}>
                  <option value="off">Без прослушивания в шаге</option>
                  <option value="before">Сначала слушаем, потом отвечаем</option>
                  <option value="after">Сначала отвечаем, потом слушаем</option>
                </select>
              )}
              <select value={node.next_id || ''} onChange={(event) => updateNode(node.id, 'next_id', event.target.value)}>
                <option value="">Следующий шаг выбирается связями</option>
                {nodes.filter((item) => item.id !== node.id).map((item) => <option key={item.id} value={item.id}>{item.label || item.id}</option>)}
              </select>
              {visible.showActions && (
                <>
              <div className="row">
                <b>Действия шага</b>
                <button className="ghost" onClick={() => addSuggestedAction(node.id, node.type)}>Добавить подходящее действие</button>
              </div>
              {suggestedActionsForType(node.type).length > 0 && (
                <p className="step-meta">Рекомендуемые действия: {suggestedActionsForType(node.type).map(([, label]) => label).join(', ')}</p>
              )}
              {(node.actions || []).map((action) => (
                <div className="card nested-card" key={action.id}>
                  <div className="editor">
                    <select value={action.type} onChange={(event) => updateAction(node.id, action.id, 'type', event.target.value)}>
                      {ACTION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                    <input value={action.target || ''} onChange={(event) => updateAction(node.id, action.id, 'target', event.target.value)} placeholder="Куда идёт действие: CRM, Google Doc, webhook" />
                    {(action.type === 'http_request' || action.type === 'webhook') && (
                      <>
                        <input value={action.url || ''} onChange={(event) => updateAction(node.id, action.id, 'url', event.target.value)} placeholder="https://... endpoint" />
                        <select value={action.method || 'POST'} onChange={(event) => updateAction(node.id, action.id, 'method', event.target.value)}>
                          <option value="GET">GET</option>
                          <option value="POST">POST</option>
                          <option value="PUT">PUT</option>
                          <option value="PATCH">PATCH</option>
                        </select>
                      </>
                    )}
                    <textarea value={action.notes || ''} onChange={(event) => updateAction(node.id, action.id, 'notes', event.target.value)} placeholder="Что делает действие в этом блоке" />
                    <button className="ghost" onClick={() => removeAction(node.id, action.id)}>Удалить действие</button>
                  </div>
                </div>
              ))}
                </>
              )}
              {visible.showBranches && (
                <>
              <div className="row">
                <b>Развилки шага</b>
                <div className="inline">
                  <button className="ghost" onClick={() => addBranch(node.id, 'default')}>Иначе</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'booking')}>Про запись</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'price')}>Про цену</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'time')}>Когда записан</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'client_found')}>Клиент найден</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'appointment_found')}>Запись найдена</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'slot_confirmed')}>Слот подтверждён</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'kb_answer_found')}>Ответ в БЗ найден</button>
                  <button className="ghost" onClick={() => addBranch(node.id, 'lead_created')}>Лид создан</button>
                </div>
              </div>
              {nodeBranches(node.id).length > 0 ? (
                nodeBranches(node.id).map((branch) => (
                  <div className="card nested-card" key={branch.id}>
                    <div className="editor">
                      <input
                        value={branch.label}
                        onChange={(event) => updateBranch(branch.id, 'label', event.target.value)}
                        placeholder="Название ветки"
                      />
                      <input
                        value={branch.condition || ''}
                        onChange={(event) => updateBranch(branch.id, 'condition', event.target.value)}
                        placeholder="Условие: default / contains:цена"
                      />
                      <select value={branch.to} onChange={(event) => updateBranch(branch.id, 'to', event.target.value)}>
                        <option value="">Куда идём дальше</option>
                        {nodes.filter((item) => item.id !== node.id).map((item) => (
                          <option key={item.id} value={item.id}>{item.label || item.id}</option>
                        ))}
                      </select>
                      <p className="step-meta">Ветка: {humanBranchLabel(branch.condition)}</p>
                      <button className="ghost" onClick={() => removeEdge(branch.id)}>Удалить ветку</button>
                    </div>
                  </div>
                ))
              ) : (
                <p className="step-meta">Если шаг может вести в разные стороны, добавь сюда человеческие ветки вместо ручного редактирования рёбер.</p>
              )}
                </>
              )}
                  </>
                );
              })()}
            </div>
          </div>
        ))}
      </section>

      <section>
        <div className="row">
          <h3>Технический JSON</h3>
          <button className="ghost" onClick={() => setShowJsonPreview((current) => !current)}>
            {showJsonPreview ? 'Скрыть JSON сценария' : 'Показать JSON сценария'}
          </button>
        </div>
        {showJsonPreview && <pre>{JSON.stringify(serializeScript(nodes, edges), null, 2)}</pre>}
      </section>
    </section>
  );
}

function Simulator({ log, scenarios, setLog, setError }) {
  const [text, setText] = useState('Хочу записаться');
  const [scenarioId, setScenarioId] = useState('');

  function run() {
    const selectedId = scenarioId || scenarios[0]?.id;
    if (!selectedId) {
      setError('Нет сценария для теста диалога');
      return;
    }
    setError('');
    const ws = new WebSocket(`ws://localhost:8000/api/voice/simulate/${selectedId}`);
    ws.onopen = () => {
      setLog([]);
      ws.send(text);
    };
    ws.onmessage = (event) => {
      const message = JSON.parse(event.data);
      setLog((current) => [...current, message]);
    };
    ws.onerror = () => setError('WebSocket simulator error');
  }

  return (
    <section className="sim">
      <h2>Тест диалога</h2>
      <div className="inline">
        <select value={scenarioId} onChange={(event) => setScenarioId(event.target.value)}>
          <option value="">Выбери сценарий</option>
          {scenarios.map((scenario) => <option key={scenario.id} value={scenario.id}>{scenario.name}</option>)}
        </select>
        <input value={text} onChange={(event) => setText(event.target.value)} />
        <button onClick={run}>Проверить</button>
      </div>
      <pre>{log.map((item) => item.text || item.type).join('')}</pre>
    </section>
  );
}

function ClientSupport() {
  return (
    <section className="panel-stack">
      <h2>Техподдержка</h2>
      <p>Клиентский чат с разработчиками. Пока это интерфейс-заготовка под будущие тикеты и быстрые обращения.</p>
      <div className="editor card panel-card">
        <input placeholder="Тема обращения" />
        <textarea placeholder="Опиши проблему: сценарий, номер, CRM, запись, аналитика" />
        <button>Отправить в поддержку</button>
      </div>
    </section>
  );
}

function PlatformSupport({ tenants }) {
  if (!tenants.length) {
    return <EmptyState icon={<Code2 size={18} />} title="Обращений пока нет" text="Когда появятся клиенты, здесь будет их канал связи с командой разработки." />;
  }
  return (
    <section className="panel-stack">
      <h2>Поддержка платформы</h2>
      <p>Здесь будут входящие обращения клиентов и быстрые ответы от команды разработки.</p>
      {tenants.map((tenant) => (
        <div className="row" key={tenant.id}>
          <b>{tenant.name}</b>
          <span>Чат поддержки</span>
        </div>
      ))}
    </section>
  );
}

createRoot(document.getElementById('root')).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>
);
