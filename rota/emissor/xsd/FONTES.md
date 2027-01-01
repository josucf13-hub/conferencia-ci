# Schemas XSD oficiais (consulta em 23/12/2026)

Método: leitura das páginas oficiais e pedidos HEAD (`curl -sI`). Nenhum pacote foi baixado. Tamanho = Content-Length em bytes. Datas = data exibida na listagem da página citada (no gov.br, a data de publicação do item no JSON público do portal).

Bases:
- CTE = `https://dfe-portal.svrs.rs.gov.br/CTE/DownloadArquivoEstatico/?sistema=CTE&tipoArquivo=2&nomeArquivo=`
- MDFE = `https://dfe-portal.svrs.rs.gov.br/MDFE/DownloadArquivoEstatico/?sistema=MDFE&tipoArquivo=2&nomeArquivo=`
- NFSE = `https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/`

## 1. CT-e 4.00

Fonte (F1): https://dfe-portal.svrs.rs.gov.br/CTE/Documentos

| Arquivo | Versão | Data | Bytes | URL direta | Fonte |
|---|---|---|---|---|---|
| `PL_CTe_400_NT2026.005 RTC SN_1.01.zip` | NT 2026.005 SN 1.01 | 02/12/2026 | 99894 | CTE + `PL_CTe_400_NT2026.005%20RTC%20SN_1.01.zip` | F1 e HEAD |
| `PL_CTe_400_NT2026.004 RTC_1.02.zip` | NT 2026.004 RTC 1.02 | 02/12/2026 | 97186 | CTE + `PL_CTe_400_NT2026.004%20RTC_1.02.zip` | F1 e HEAD |
| `PL_CTe_400.zip` (base 4.00, antigo) | 4.00 | 28/04/2023 | 72941 | CTE + `PL_CTe_400.zip` | F1 e HEAD |
| `PL_CTeDistDFe_100.zip` (distribuição) | 1.00 | 01/07/2015 | 5501 | CTE + `PL_CTeDistDFe_100.zip` | F1 e HEAD |

[ABERTO] Não conferi se o pacote 2026.005 SN já contém o 2026.004 (exige abrir os zips). Os dois têm a mesma data.

[FATO] O portal nacional está atrás do SVRS nestes dois (F2: https://www.cte.fazenda.gov.br/portal/listaConteudo.aspx?tipoConteudo=0xlG1bdBass= , HEAD em `exibirArquivo.aspx`):

| Arquivo | Data | Bytes | URL direta |
|---|---|---|---|
| `PL_CTe_400_NT2026.005 RTC SN_1.00_corr.zip` | 11/11/2026 | 98680 | https://www.cte.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=jLXuXo1j17A%3D |
| `PL_CTe_400_NT2026.004 RTC_1.01_corr.zip` | 11/11/2026 | 95817 | https://www.cte.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=QwdGTKSlBAQ%3D |
| `PL_CTe_400_NT2026.001 RTC_VincPgto_1.01c_corr.zip` (último rotulado "Pacote de Liberação 4.00") | 08/06/2026 | 92782 | https://www.cte.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=2oAI3pZFSWk%3D |

[RECOMENDADO] Usar o SVRS (F1) como origem.

## 2. MDF-e 3.00

Fonte (F3): https://dfe-portal.svrs.rs.gov.br/Mdfe/Documentos

| Arquivo | Versão | Data | Bytes | URL direta | Fonte |
|---|---|---|---|---|---|
| `PL_MDFe_300b_NT012025_1.04.zip` (mais recente) | 3.00b, NT 2025.001 v1.04 | 25/04/2026 | 56846 | MDFE + `PL_MDFe_300b_NT012025_1.04.zip` | F3 e HEAD |
| `PL_MDFeDistDFe_100.zip` (distribuição) | 1.00 | 23/03/2016 | 7377 | MDFE + `PL_MDFeDistDFe_100.zip` | F3 e HEAD |

O portal nacional de CT-e (F2) ainda lista `PL_MDFe_300b_NT012025_1.03.zip` (10/10/2025, 56523 bytes, https://www.cte.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=KnJNEIBHgBg%3D).

## 3. NFS-e Nacional (DPS e eventos)

Páginas: F4 = NFSE + `documentacao-atual`; F5 = NFSE + `producao-restrita`; F6 = NFSE + `rtc`. A listagem não aparece no HTML estático; li pelo JSON público (`https://www.gov.br/nfse/++api++/pt-br/...`). Para a URL direta, acrescente `/@@download/file`.

| Arquivo servido | Ambiente e versão | Data | Bytes | URL direta | Fonte |
|---|---|---|---|---|---|
| `Esquemas XSD-v1.02-20261208.zip` | Produção, 1.02 (NT009) | 09/12/2026 UTC (nome: 20261208) | 40174 | NFSE + `documentacao-atual/esquemas-xsd-v1.02-20261208.zip/@@download/file` | F4 e HEAD |
| `NFSe-ESQUEMAS_XSD-v1.01-20260209.zip` | Produção, 1.01 (NT004+NT007), em paralelo | nome: 09/02/2026; data de publicação não informada | 65640 | NFSE + `documentacao-atual/esquemas-xsd-v1.01-20260209.zip/@@download/file` | F4 e HEAD |
| `Esquemas XSD Produção Restrita 20261208.zip` | Produção restrita | 08/12/2026 | 40174 | NFSE + `producao-restrita/esquemas-xsd-producao-restrita-20261208.zip/@@download/file` | F5 e HEAD |
| `esquemas-producao-restrita-20261124.zip` | Produção restrita, anterior | 25/11/2026 | 39728 | NFSE + `producao-restrita/esquemas-xsd-producao-restrita-20261124.zip/@@download/file` | F5 e HEAD |
| `PL_NFSE_NT04_RTCv101(Esquemas).zip` | RTC NT004 v1.01.02, antigo | modificado em 23/10/2025 | 36025 | NFSE + `rtc/pl_nfse_nt04_rtcv101-esquemas.zip/@@download/file` | F6 e HEAD |

[ABERTO] Não conferi o conteúdo dos zips. A presença dos XSDs de DPS e de eventos em cada pacote não foi verificada (os leiautes correspondentes são o Anexo I, DPS/NFS-e, e o Anexo II, eventos, listados em F4).

Atenção: a página `nfse/pt-br/nfs-e-via/.../arquivos-dos-esquemas-xsd`, que aparece em buscas, é da NFS-e Via (outro produto), não da NFS-e Nacional.

## 4. PAA

[FATO] Nas listagens de schemas de F1 e F3 não há pacote próprio de PAA. Há só as notas técnicas em PDF: `CTe_Nota_Tecnica_2024_003_PAA_v1.01.pdf` (F1) e `MDFe_Nota_Tecnica_2022_02_PAA_v1.02.pdf` (F3). Os pacotes de distribuição de DF-e estão nas tabelas 1 e 2.

[ABERTO] Não achei "DFeDistPAA" nem "DFeManSitPAA" em fonte pública (duas buscas). Não li os PDFs das notas (seria baixar) nem a lista de schemas do portal da NF-e (respondeu 302 ao pedido simples), onde há uma NT de PAA própria da NF-e. Não dá para afirmar que os schemas não existem.

## 5. CIOT (ANTT)

Fonte (F7): https://www.gov.br/antt/pt-br/assuntos/cargas/ciot-para-todos-1/documentos-tecnicos/piso-minimo-ciot

[FATO] A página não lista XSD nem JSON Schema. O documento técnico de especificação é o DCS (Documento de Campos e Serviços), em PDF: https://www.gov.br/antt/pt-br/assuntos/cargas/ciot-para-todos-1/dcs_pef_v1-2.pdf (versão 1.2 pelo nome do arquivo). A página também oferece binários, fora do escopo.

[ABERTO] Tamanho e data do DCS: o HEAD respondeu 403. Não conferi se o PDF traz schemas embutidos no texto.
