# Site de teste e avisos por e-mail

## Qual caminho usar

O backend precisa estar no mesmo PC que o Arduino, porque fala com ele pela
serial. Por isso são dois cenários:

| Cenário | Como | Quando |
|---|---|---|
| **A. Demo com o armário de verdade** | backend no PC do armário + túnel HTTPS | apresentação e testes com hardware |
| **B. Site de teste sem hardware** | backend em `--fake` num serviço de nuvem | a equipe ou o professor testarem a loja e o painel pelo celular |

### A. PC do armário + Cloudflare Quick Tunnel (recomendado para a demo)

1. MongoDB local rodando (ou um cluster gratuito no MongoDB Atlas, veja B).
2. Sobe o backend normalmente: `python -m backend.main`.
3. Instala o `cloudflared` e roda `cloudflared tunnel --url http://localhost:8000`.
   Ele imprime um endereço `https://<algo>.trycloudflare.com` que abre a loja
   de qualquer celular, sem abrir porta no roteador e sem conta.
4. Antes de subir o backend, define:
   - `COOKIE_SEGURO=1` (o túnel é HTTPS, então o cookie de sessão pode exigir HTTPS);
   - `URL_PUBLICA=https://<algo>.trycloudflare.com` (vai no texto dos avisos);
   - `SECRET_KEY` e `PAINEL_SENHA` fortes, porque agora o painel está na internet.

O endereço muda a cada vez que o túnel sobe. Para um endereço fixo é preciso
um túnel com conta e domínio, o que não vale a pena para a disciplina.

### B. Nuvem em modo `--fake` (Render + MongoDB Atlas)

1. Cria um cluster gratuito (M0) no MongoDB Atlas e copia a connection string.
2. No Render, cria um *Web Service* a partir do repositório:
   - build: `pip install -r backend/requirements.txt`
   - start: `python -m backend.main --fake --host 0.0.0.0 --porta-http $PORT`
   - variáveis: `MONGO_URL`, `SECRET_KEY`, `PAINEL_SENHA`, `COOKIE_SEGURO=1`,
     `URL_PUBLICA`, e prazos curtos para a demo (`PRAZO_RETIRADA_MIN=5`,
     `PRAZO_DEPOSITO_MIN=5`).
3. Sem Arduino, a "Bancada de simulação" do painel faz o papel do hardware
   (abrir/fechar porta, código válido, expirar).

No plano gratuito o serviço dorme depois de um tempo sem acesso e demora
alguns segundos para acordar no primeiro acesso. Para teste isso não atrapalha.

## Avisos ao cliente

Os avisos (porta reservada, pronto para retirada, prazo vencido, cancelado)
saem de `backend/notificacoes.py`. Todos ficam gravados no banco e aparecem
na loja em **Avisos**, então a demo funciona sem e-mail nenhum.

| `NOTIFICACAO_MODO` | O que acontece |
|---|---|
| `log` (padrão) | grava no banco e imprime no terminal |
| `smtp` | também manda e-mail usando `SMTP_HOST`, `SMTP_PORTA` (587), `SMTP_USUARIO`, `SMTP_SENHA`, `SMTP_REMETENTE` |

Para testar com e-mail de verdade, o jeito mais simples é uma conta Gmail da
equipe com **senha de app** (`SMTP_HOST=smtp.gmail.com`). O envio roda numa
thread separada; se falhar, aparece `ALERTA_EMAIL_FALHOU` no painel e o
armário continua funcionando.

O aviso **nunca leva o código**: ele manda o cliente para a loja, onde ele
entra na conta e vê (ou gera) o código. Assim um e-mail vazado não abre porta.
