import { type ReactNode, useState } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ErrorBoundary } from '@/components/error-boundary';
import { Toaster } from '@/components/ui/toaster';
import { TooltipProvider } from '@/components/ui/tooltip';
import NotFound from '@/pages/not-found';
import {
  ArrowLeft,
  ArrowUpLeft,
  Check,
  ChevronDown,
  CircleHelp,
  Clock3,
  Copy,
  Eye,
  Gauge,
  Menu,
  MessageCircle,
  Radio,
  RefreshCw,
  ScanLine,
  Server,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import {
  Route,
  Switch,
  useLocation,
  Router as WouterRouter,
} from 'wouter';

const queryClient = new QueryClient();

type CheckState = 'idle' | 'checking' | 'checked';

function BrandMark() {
  return (
    <div className="flex items-center gap-3" dir="ltr">
      <div className="relative flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl bg-[hsl(var(--accent))] text-[hsl(var(--accent-foreground))] shadow-sm">
        <Eye className="relative z-10 h-5 w-5" strokeWidth={2.4} />
        <span className="absolute -bottom-2 -left-2 h-6 w-6 rounded-full border border-[hsl(var(--primary)/.22)]" />
      </div>
      <div className="leading-none">
        <p className="font-mono-app text-[10px] font-medium uppercase tracking-[0.18em] text-[hsl(var(--muted-foreground))]">
          Shadow / Hunter
        </p>
        <p className="mt-1 text-sm font-bold text-[hsl(var(--foreground))]">غرفة المطاردة</p>
      </div>
    </div>
  );
}

function StatusOrb({ state }: { state: CheckState }) {
  const label = state === 'checking' ? 'جارٍ الفحص' : state === 'checked' ? 'الواجهة متاحة' : 'بانتظار الفحص';
  return (
    <div className="relative mx-auto flex h-52 w-52 items-center justify-center">
      <div className="absolute inset-0 rounded-full border border-[hsl(var(--accent)/.2)]" />
      <div className="absolute inset-5 rounded-full border border-dashed border-[hsl(var(--accent)/.35)]" />
      <div className="absolute inset-12 rounded-full bg-[hsl(var(--accent)/.08)] ring-1 ring-[hsl(var(--accent)/.22)]" />
      <div className="absolute right-7 top-8 h-2 w-2 rounded-full bg-[hsl(var(--accent))] status-pulse" />
      <div className="absolute bottom-8 left-8 h-1.5 w-1.5 rounded-full bg-[hsl(var(--accent)/.75)]" />
      <div className="relative flex flex-col items-center text-center">
        <Radio className={`h-7 w-7 text-[hsl(var(--accent))] ${state === 'checking' ? 'animate-pulse' : ''}`} strokeWidth={1.7} />
        <span className="mt-3 text-sm font-semibold text-[hsl(var(--card-foreground))]">{label}</span>
        <span className="mt-1 font-mono-app text-[9px] uppercase tracking-[0.14em] text-[hsl(var(--card-foreground)/.5)]">
          Local console
        </span>
      </div>
    </div>
  );
}

function CheckPanel() {
  const [state, setState] = useState<CheckState>('idle');
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  const runCheck = () => {
    if (state === 'checking') return;
    setState('checking');
    window.setTimeout(() => {
      setState('checked');
      setCheckedAt(
        new Intl.DateTimeFormat('ar-SA', {
          hour: '2-digit',
          minute: '2-digit',
        }).format(new Date()),
      );
    }, 650);
  };

  return (
    <section
      id="status"
      className="relative overflow-hidden rounded-[1.75rem] bg-[hsl(var(--primary))] p-6 text-[hsl(var(--primary-foreground))] shadow-xl sm:p-8"
      aria-labelledby="check-title"
    >
      <div className="pointer-events-none absolute -left-20 -top-24 h-64 w-64 rounded-full border border-[hsl(var(--accent)/.13)]" />
      <div className="pointer-events-none absolute -left-12 -top-16 h-48 w-48 rounded-full border border-[hsl(var(--accent)/.1)]" />
      <div className="relative">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="font-mono-app text-[10px] uppercase tracking-[0.18em] text-[hsl(var(--accent))]">01 / live status</p>
            <h2 id="check-title" className="mt-3 text-xl font-bold leading-relaxed text-[hsl(var(--card))]">مركز التحقق</h2>
          </div>
          <ScanLine className="h-5 w-5 text-[hsl(var(--accent)/.7)]" strokeWidth={1.5} />
        </div>
        <StatusOrb state={state} />
        <div className="border-t border-[hsl(var(--card)/.12)] pt-4">
          <div className="flex items-center justify-between text-xs">
            <span className="text-[hsl(var(--card)/.55)]">آخر فحص</span>
            <span data-testid="text-last-check" className="font-mono-app text-[11px] text-[hsl(var(--card)/.8)]">
              {checkedAt ?? 'لم يُجرَ بعد'}
            </span>
          </div>
          <button
            type="button"
            data-testid="button-check-status"
            onClick={runCheck}
            disabled={state === 'checking'}
            className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-[hsl(var(--accent))] px-4 py-3 text-sm font-bold text-[hsl(var(--accent-foreground))] transition-transform hover:-translate-y-0.5 disabled:cursor-wait disabled:opacity-70"
          >
            {state === 'checking' ? <RefreshCw className="h-4 w-4 animate-spin" /> : state === 'checked' ? <Check className="h-4 w-4" /> : <Gauge className="h-4 w-4" />}
            {state === 'checking' ? 'يتم الفحص الآن' : state === 'checked' ? 'إعادة فحص الحالة' : 'فحص الحالة'}
          </button>
          <p data-testid="status-disclaimer" className="mt-3 text-center text-[10px] leading-6 text-[hsl(var(--card)/.46)]">
            الفحص يؤكد جاهزية هذه الصفحة فقط، ولا يستبدل مراقبة عملية Discord.
          </p>
        </div>
      </div>
    </section>
  );
}

function MetricCard({
  icon,
  label,
  value,
  note,
  accent = false,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  note: string;
  accent?: boolean;
}) {
  return (
    <div className={`rounded-2xl border p-5 ${accent ? 'border-[hsl(var(--accent)/.55)] bg-[hsl(var(--accent)/.13)]' : 'border-[hsl(var(--border))] bg-[hsl(var(--card)/.58)]'}`}>
      <div className="flex items-center justify-between">
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-[hsl(var(--primary)/.07)] text-[hsl(var(--primary))]">{icon}</span>
        {accent && <span className="h-2 w-2 rounded-full bg-[hsl(var(--accent))]" />}
      </div>
      <p className="mt-5 text-xs text-[hsl(var(--muted-foreground))]">{label}</p>
      <p data-testid={`metric-value-${label}`} className="mt-1 text-lg font-bold">{value}</p>
      <p className="mt-1 text-[11px] text-[hsl(var(--muted-foreground))]">{note}</p>
    </div>
  );
}

function Step({ number, title, children }: { number: string; title: string; children: ReactNode }) {
  return (
    <article className="group relative border-t border-[hsl(var(--border))] pt-5">
      <div className="flex items-start justify-between gap-4">
        <span className="font-mono-app text-xs font-medium text-[hsl(var(--accent-foreground))] [text-shadow:0_1px_0_hsl(var(--accent))]">{number}</span>
        <ArrowUpLeft className="h-4 w-4 text-[hsl(var(--muted-foreground)/.55)] transition-transform group-hover:-translate-y-1 group-hover:translate-x-1" />
      </div>
      <h3 className="mt-8 text-base font-bold leading-8 text-[hsl(var(--foreground))]">{title}</h3>
      <p className="mt-2 text-sm leading-8 text-[hsl(var(--muted-foreground))]">{children}</p>
    </article>
  );
}

function Home() {
  return (
    <main dir="rtl" className="min-h-[100dvh] overflow-hidden bg-[hsl(var(--background))] text-[hsl(var(--foreground))]">
      <div className="pointer-events-none fixed inset-0 z-0 shadow-grid opacity-60" />
      <div className="relative z-10">
        <header className="mx-auto flex max-w-7xl items-center justify-between px-5 py-6 sm:px-8 lg:px-12">
          <a href="#top" data-testid="link-brand" className="focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[hsl(var(--accent))] rounded-lg">
            <BrandMark />
          </a>
          <nav className="hidden items-center gap-8 text-xs font-semibold text-[hsl(var(--muted-foreground))] md:flex" aria-label="التنقل الرئيسي">
            <a href="#status" data-testid="link-status" className="transition-colors hover:text-[hsl(var(--foreground))]">الحالة</a>
            <a href="#connect" data-testid="link-connect" className="transition-colors hover:text-[hsl(var(--foreground))]">إضافة البوت</a>
            <a href="#trust" data-testid="link-trust" className="transition-colors hover:text-[hsl(var(--foreground))]">ملاحظات التشغيل</a>
          </nav>
          <a href="#connect" data-testid="link-mobile-menu" className="flex h-10 w-10 items-center justify-center rounded-xl border border-[hsl(var(--border))] bg-[hsl(var(--card)/.5)] md:hidden">
            <Menu className="h-4 w-4" />
            <span className="sr-only">فتح التنقل</span>
          </a>
        </header>

        <div id="top" className="mx-auto grid max-w-7xl gap-12 px-5 pb-20 pt-12 sm:px-8 lg:grid-cols-[1.06fr_.94fr] lg:items-center lg:gap-20 lg:px-12 lg:pb-28 lg:pt-20">
          <section className="animate-rise" aria-labelledby="hero-title">
            <div className="flex items-center gap-3 text-[11px] font-semibold text-[hsl(var(--muted-foreground))]">
              <span className="h-px w-8 bg-[hsl(var(--accent-foreground))]" />
              <span className="font-mono-app tracking-[0.14em]">SH-OPS / 2025</span>
            </div>
            <h1 id="hero-title" className="tracking-display text-balance mt-7 max-w-2xl text-[clamp(2.75rem,7vw,6.5rem)] font-extrabold leading-[1.18]">
              أبقِ <span className="relative inline-block text-[hsl(var(--accent-foreground))] after:absolute after:bottom-1 after:right-0 after:-z-10 after:h-3 after:w-full after:bg-[hsl(var(--accent))]" >المطاردة</span><br />
              تحت السيطرة.
            </h1>
            <p className="mt-7 max-w-xl text-base leading-9 text-[hsl(var(--muted-foreground))] sm:text-lg">
              لوحة تشغيل هادئة لبوت <span dir="ltr" className="font-mono-app text-sm text-[hsl(var(--foreground))]">Shadow Hunter</span> العربي. اعرف ما تحتاجه قبل بدء الجولة، واربط خادمك دون تخمين.
            </p>
            <div className="mt-9 flex flex-wrap items-center gap-4">
              <a href="#status" data-testid="link-hero-status" className="inline-flex items-center gap-2 rounded-xl bg-[hsl(var(--primary))] px-5 py-3.5 text-sm font-bold text-[hsl(var(--primary-foreground))] shadow-md transition-transform hover:-translate-y-0.5">
                اذهب إلى مركز التحقق
                <ArrowLeft className="h-4 w-4" />
              </a>
              <a href="#connect" data-testid="link-hero-connect" className="inline-flex items-center gap-2 px-2 py-3.5 text-sm font-semibold text-[hsl(var(--muted-foreground))] transition-colors hover:text-[hsl(var(--foreground))]">
                كيف أضيفه؟
                <ChevronDown className="h-4 w-4" />
              </a>
            </div>
            <div className="mt-12 flex items-center gap-3 border-t border-[hsl(var(--border))] pt-5">
              <div className="flex -space-x-2 space-x-reverse">
                <span className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-[hsl(var(--background))] bg-[hsl(var(--primary))] font-mono-app text-[9px] text-[hsl(var(--primary-foreground))]">01</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-[hsl(var(--background))] bg-[hsl(var(--accent))] font-mono-app text-[9px] text-[hsl(var(--accent-foreground))]">02</span>
                <span className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-[hsl(var(--background))] bg-[hsl(var(--card))] font-mono-app text-[9px]">03</span>
              </div>
              <p className="text-[11px] leading-5 text-[hsl(var(--muted-foreground))]">ثلاث خطوات واضحة<br />من الإضافة إلى أول جولة.</p>
            </div>
          </section>
          <div className="animate-rise animate-rise-delay-2">
            <CheckPanel />
          </div>
        </div>

        <section className="mx-auto max-w-7xl px-5 pb-20 sm:px-8 lg:px-12" aria-labelledby="snapshot-title">
          <div className="mb-5 flex items-end justify-between gap-6">
            <div>
              <p className="font-mono-app text-[10px] uppercase tracking-[0.17em] text-[hsl(var(--muted-foreground))]">02 / snapshot</p>
              <h2 id="snapshot-title" className="mt-2 text-xl font-bold">الحالة في لمحة</h2>
            </div>
            <p className="hidden max-w-xs text-left text-[11px] leading-5 text-[hsl(var(--muted-foreground))] sm:block">لا نخفي ما لا نعرفه. تظهر حالة الربط بعد إعداد البوت في Discord.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <MetricCard icon={<Server className="h-4 w-4" />} label="حالة الواجهة" value="متاحة الآن" note="صفحة العمليات تستجيب" accent />
            <MetricCard icon={<MessageCircle className="h-4 w-4" />} label="ربط Discord" value="بحاجة إلى إعداد" note="أضف البوت إلى خادمك أولًا" />
            <MetricCard icon={<Clock3 className="h-4 w-4" />} label="آخر تحقق" value="عند الطلب" note="لا توجد مراقبة خلفية مفعّلة" />
          </div>
        </section>

        <section id="connect" className="border-y border-[hsl(var(--border))] bg-[hsl(var(--card)/.45)]" aria-labelledby="connect-title">
          <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:px-12 lg:py-28">
            <div className="grid gap-12 lg:grid-cols-[.7fr_1.3fr] lg:gap-24">
              <div className="animate-rise">
                <p className="font-mono-app text-[10px] uppercase tracking-[0.17em] text-[hsl(var(--muted-foreground))]">03 / connect</p>
                <h2 id="connect-title" className="mt-5 max-w-sm text-3xl font-extrabold leading-[1.55] tracking-tight sm:text-4xl">إضافة البوت ليست متاهة.</h2>
                <p className="mt-5 max-w-sm text-sm leading-8 text-[hsl(var(--muted-foreground))]">اتبع المسار القصير، ثم استخدم مركز التحقق لتعرف أين تقف. لا تحتاج إلى مغادرة لوحة العمليات لتفهم الخطوة التالية.</p>
                <div className="mt-8 inline-flex items-center gap-2 rounded-full border border-[hsl(var(--border))] px-3 py-2 text-[10px] text-[hsl(var(--muted-foreground))]">
                  <ShieldCheck className="h-3.5 w-3.5 text-[hsl(var(--accent-foreground))]" />
                  <span>صلاحيات واضحة، دون وصول زائد</span>
                </div>
              </div>
              <div className="grid gap-10 sm:grid-cols-3 sm:gap-6">
                <Step number="01" title="جهّز رابط الدعوة">من بوابة تطبيق Discord، افتح رابط دعوة البوت الذي تملكه.</Step>
                <Step number="02" title="أضفه إلى الخادم">اختر الخادم المطلوب وراجع الصلاحيات قبل تأكيد الإضافة.</Step>
                <Step number="03" title="تحقق قبل اللعب">عد إلى هنا واضغط «فحص الحالة» لتتأكد من جاهزية لوحة العمليات.</Step>
              </div>
            </div>
          </div>
        </section>

        <section id="trust" className="mx-auto max-w-7xl px-5 py-20 sm:px-8 lg:px-12 lg:py-28" aria-labelledby="trust-title">
          <div className="grid gap-12 lg:grid-cols-[.78fr_1.22fr] lg:items-start">
            <div>
              <p className="font-mono-app text-[10px] uppercase tracking-[0.17em] text-[hsl(var(--muted-foreground))]">04 / operating notes</p>
              <h2 id="trust-title" className="mt-5 max-w-md text-3xl font-extrabold leading-[1.55] tracking-tight">الوضوح جزء من اللعبة.</h2>
              <p className="mt-5 max-w-md text-sm leading-8 text-[hsl(var(--muted-foreground))]">هذه ليست لوحة تحكم تتظاهر بأنها أكثر مما هي عليه. إنها نقطة مرجعية صغيرة تساعد مدير الخادم على اتخاذ القرار الصحيح.</p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-2xl bg-[hsl(var(--primary))] p-6 text-[hsl(var(--primary-foreground))] sm:col-span-2">
                <Terminal className="h-5 w-5 text-[hsl(var(--accent))]" strokeWidth={1.7} />
                <h3 className="mt-10 text-lg font-bold">لا أوامر وهمية هنا.</h3>
                <p className="mt-2 max-w-lg text-sm leading-7 text-[hsl(var(--card)/.62)]">لا نعرض أدوات إدارة غير موجودة، ولا نعد بمراقبة صامتة في الخلفية. عندما تتصل طبقة الصحة الفعلية، ستظهر نتيجتها بوضوح.</p>
              </div>
              <div className="rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card)/.58)] p-6">
                <CircleHelp className="h-5 w-5 text-[hsl(var(--muted-foreground))]" strokeWidth={1.7} />
                <h3 className="mt-8 text-sm font-bold">لمن هذه الصفحة؟</h3>
                <p className="mt-2 text-xs leading-7 text-[hsl(var(--muted-foreground))]">لمدير الخادم الذي يريد صورة سريعة قبل دعوة اللاعبين.</p>
              </div>
              <div className="rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card)/.58)] p-6">
                <Copy className="h-5 w-5 text-[hsl(var(--muted-foreground))]" strokeWidth={1.7} />
                <h3 className="mt-8 text-sm font-bold">ماذا لا نفعل؟</h3>
                <p className="mt-2 text-xs leading-7 text-[hsl(var(--muted-foreground))]">لا نخزّن بيانات خادمك في هذه الواجهة، ولا نطلب تسجيل دخول.</p>
              </div>
            </div>
          </div>
        </section>

        <footer className="border-t border-[hsl(var(--border))]">
          <div className="mx-auto flex max-w-7xl flex-col gap-5 px-5 py-8 sm:flex-row sm:items-center sm:justify-between sm:px-8 lg:px-12">
            <BrandMark />
            <div className="flex items-center gap-5 text-[11px] text-[hsl(var(--muted-foreground))]">
              <span className="font-mono-app">v0.1 / operations companion</span>
              <a href="#top" data-testid="link-back-top" className="inline-flex items-center gap-1 font-semibold hover:text-[hsl(var(--foreground))]">
                إلى الأعلى <ArrowUpLeft className="h-3.5 w-3.5" />
              </a>
            </div>
          </div>
        </footer>
      </div>
    </main>
  );
}

function Router() {
  return (
    <RoutedErrorBoundary>
      <Switch>
        <Route path="/" component={Home} />
        <Route component={NotFound} />
      </Switch>
    </RoutedErrorBoundary>
  );
}

function RoutedErrorBoundary({ children }: { children: ReactNode }) {
  const [location] = useLocation();
  return <ErrorBoundary resetKey={location}>{children}</ErrorBoundary>;
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <WouterRouter base={import.meta.env.BASE_URL.replace(/\/$/, '')}>
          <Router />
        </WouterRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>
  );
}

export default App;