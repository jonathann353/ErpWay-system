# Dependências e lockfile

Atualizado em 25/12/2026 para fechar o achado H03 da auditoria de
homologação.

## Como funciona

- `requirements.in` lista somente as dependências diretas, com versão
  exata.
- `requirements.txt` é o lockfile instalado localmente e no deploy: traz
  diretas e transitivas, todas com versão exata.
- Para atualizar, altere `requirements.in`, regenere o lockfile e rode a
  suíte completa antes de publicar:

```bash
pip install pip-tools pip-audit
pip-compile --upgrade --strip-extras requirements.in
pip-audit -r requirements.txt
python -m pip install -r requirements.txt
```

Não edite `requirements.txt` à mão.

## Atualizações deste pacote

| Pacote | Antes | Depois | Motivo |
|---|---:|---:|---|
| Django | 5.2.1 | 5.2.20 | Último patch da série LTS 5.2; fecha os CVEs apontados |
| requests | 2.32.3 | 2.34.2 | Correções de segurança posteriores |
| python-dotenv | 1.1.0 | 1.2.4 | Correção de segurança posterior |
| matplotlib | 3.10.3 | 3.11.2 | Atualização compatível da série 3.x |
| mercadopago | 2.3.0 | 2.4.0 | Último da série 2.x usada pelo Pix |
| psycopg[binary] | 3.2.9 | 3.3.11 | Atualização compatível da série 3.x |
| reportlab | 4.4.2 | 4.5.1 | Atualização compatível da série 4.x |
| supabase | 2.34.2 | 2.34.3 | Patch da série atual |
| redis | 5.2.1 | 5.3.1 | Último da série 5.x |
| whitenoise | 6.8.2 | 6.12.0 | Atualização compatível da série 6.x |

Gunicorn, python-dateutil, segno, openpyxl e Pillow já estavam na versão
escolhida para a série em uso e foram mantidos. Não houve salto de versão
maior neste pacote, para não misturar correção de segurança com mudança de
API de SDK ou servidor.

## Resíduo conhecido

`pip-audit -r requirements.txt` aponta uma única vulnerabilidade:

- **Pillow 13.0.0 — CVE-2026-137940**, sem versão corrigida publicada na
  data desta atualização. Versões anteriores também aparecem afetadas,
  algumas com mais CVEs, então voltar versão piora o quadro. Manter
  13.0.0, acompanhar o lançamento da correção e atualizar assim que sair.
  O upload de foto/logo já valida tipo, tamanho e dimensões e reprocessa a
  imagem no servidor; isso reduz exposição, mas não elimina o resíduo.

Fora esse item, o `pip-audit` do lockfile ficou limpo.

## Prova executada

- Instalação limpa em ambiente novo a partir de `requirements.txt`.
- `pip check` sem conflitos.
- Suíte completa explícita: 457 testes OK.
- `manage.py check` limpo e `makemigrations --check --dry-run` sem
  mudanças.
- Smoke de login, PDF e Pix com mock: OK.
