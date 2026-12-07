# Демо-трейдер · Cloudflare Workers Free

Варіант попереднього Python-бота. Не з’єднується з рахунком Binance, не потребує ключів Binance й не виконує реальних ордерів. У тестовій моделі 100 USDT, до 20 ліквідних USDT-перпетуалів, не більше двох позицій, без плеча.

## Запуск із iPhone/iPad

1. У Safari відкрий [Cloudflare Dashboard](https://dash.cloudflare.com/), вибери **Workers & Pages → Create application → Import a repository**. Підключи GitHub і вибери **ai-binance-trader**. Якщо GitHub попросить дозволи, вибери **Only select repositories** і познач тільки цей репозиторій.
2. **Worker name: ai-binance-trader-paper**, **Production branch: cloudflare-paper-v1**, корінь репозиторію без підпапки, **Deploy command: npx wrangler@4 deploy**. Окрема команда збірки не потрібна. Не вмикай платний тариф. За потреби вибери в Safari «Запитати настільний вебсайт».
3. Після деплою в меню самого Worker відкрий **Settings → Variables and Secrets → Add**. Тип **Secret** для обох: **TELEGRAM_BOT_TOKEN** (від @BotFather) та **TELEGRAM_PAIR_CODE** (випадковий код довжиною 20–128 символів: латинські літери, цифри, дефіс або підкреслення). Не додавай їх до GitHub, build variables або чатів ChatGPT. Якщо токен уже публікувався, перевипусти його через @BotFather.
4. Застосуй зміни. У приватному чаті з @AIBinanceTrader_bot надішли **/pair ТВІЙ_КОД**, дочекайся відповіді й видали повідомлення з кодом. Далі **/status**. Початковий віртуальний баланс має бути 100 USDT.
5. **/on** дозволяє нові демовходи, **/off** ставить їх на паузу, **/status** показує баланс закритих угод і стан даних. Cron перевіряє повідомлення раз на хвилину. Перед запуском вимкни інші процеси з цим самим токеном. Чинний Telegram webhook конфліктуватиме з опитуванням.

## Перевірка

У **Settings → Triggers** має з’явитися Cron щохвилини; новий тригер може поширюватися до 15 хвилин. Після /on перевір /status біля наступного закриття 15-хвилинної свічки. Якщо Binance недоступний з боку хостингу, бот не відкриває нові позиції на неповних даних і показує помилку. Не змінюй регіон чи мережу задля обходу обмежень.

Ціни умовні: стопи перевіряються на закритих свічках, прибутковість не підтверджено. Стан зберігається в SQLite Durable Object. Нові входи вимкнені на першому запуску. /off не припиняє розрахунок виходів для вже відкритих позицій.

Локальні тести: **node --test worker.test.mjs**.

[GitHub integration](https://developers.cloudflare.com/workers/ci-cd/builds/git-integration/github-integration/) · [Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) · [Cron](https://developers.cloudflare.com/workers/configuration/cron-triggers/) · [Durable Objects pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/)
