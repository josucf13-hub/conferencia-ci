// O contador convidado (#125): os documentos fiscais de cada cliente que o convidou e as chaves de API para o sistema
// dele. Só leitura. API em rota/nucleo/contador.py e rota/emissor/contador.py; contrato em docs/api-contador.md. O cliente é
// o Emitente. Serve ao Nota Fácil Caminhoneiro e ao Fechou Frete; o contador não tem ação principal, e nada do Frete aparece aqui.
import { useCallback, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from '../api';
import { Carregando, OssoLinhas, OssoPlaca } from '../carregando';
import { compartilhar } from '../compartilhar';
import { Botao, Campo, Escolha, useAcao } from '../componentes';
import { Aviso, botoes, daEscolha, data, documento, e, Lista, Placa, Selo, Situacao, Tela, Texto, Titulo, useLargo, type Tom } from '../pecas';
import { semSinal } from '../rascunho';
import { useAoVoltar } from '../reler';
import { alvo, cor, raio } from '../tema';

const NUCLEO = 'rota.nucleo.contador.';
const LER = 'rota.emissor.contador.';
type Emitente = {
  name: string;
  emitente: string;
  razao_social: string;
  documento: string;
  chaves: { name: string; final: string; vence_em: string }[];
};
type Meus = { convites: Emitente[]; emitentes: Emitente[] };
type Documento = {
  tipo: string; numero: number; serie: number; chave: string; situacao: string; autorizado_em: string;
  origem_municipio: string; origem_uf: string; destino_municipio: string; destino_uf: string;
};
const PDF: Record<string, string> = { 'CT-e': 'DACTE', 'MDF-e': 'DAMDFE' }; // a NFS-e não tem
const PLANILHA = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const virar = (data: string, de: string, para: string) => data.split(de).reverse().join(para);
/** "2026-12" por extenso; o que ainda não é um mês volta como veio. */
const porExtenso = (mes: string) => (/^\d{4}-(0[1-9]|1[0-2])$/.test(mes) ? new Date(`${mes}-01T00:00:00Z`).toLocaleDateString('pt-BR', { month: 'long', year: 'numeric', timeZone: 'UTC' }) : mes);
const mesDeHoje = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; // no fuso do aparelho
// As cores do documento na lista (as situações do Frete que têm a mesma cor) e na tabela.
const NA_LISTA: Record<string, string> = { Autorizado: 'Concluído', Encerrado: 'Encerrada', Cancelado: 'Cancelado' };
const NA_TABELA: Record<string, Tom> = { Autorizado: 'ok', Encerrado: 'neutro', Cancelado: 'neutro' };

export default function Contador() {
  const [meus, setMeus] = useState<Meus>();
  const [escolhido, setEscolhido] = useState('');
  const [digitado, setDigitado] = useState(() => virar(mesDeHoje(), '-', '/')); // MM/AAAA; o servidor lê AAAA-MM
  const mes = virar(digitado.trim(), '/', '-');
  const [lidos, setLidos] = useState<{ emitente: string; mes: string; lista: Documento[] }>();
  const [venceEm, setVenceEm] = useState('');
  const [nova, setNova] = useState<{ acesso: string; chave: string }>();
  const [aviso, setAviso] = useState('');
  const [fazendo, setFazendo] = useState(''); // o que demora: buscar o mês e preparar o arquivo
  const { erro, ocupado, agir: umaVez, calado } = useAcao();
  const vez = useRef(0); // a leitura que começou antes de uma resposta não passa por cima dela
  const mostrar = (novos?: Meus) => {
    vez.current++;
    setMeus(novos);
  };

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const novos = await chamar(`${NUCLEO}meus`);
      if (minha === vez.current) setMeus(novos);
    } catch (motivo) {
      if (minha !== vez.current) return;
      if (!semSinal(motivo)) setMeus(undefined); // o servidor recusou: nada do que estava aqui vale
      throw motivo;
    }
  }, []);
  useAoVoltar(useCallback(() => calado(ler), [calado, ler]));
  const agir = (acao: () => Promise<unknown>, espera = '') =>
    umaVez(async () => {
      setAviso('');
      setFazendo(espera);
      try {
        await acao();
      } catch (motivo) {
        // Se o acesso foi retirado, o cliente e os documentos dele somem da tela. Sem sinal não há o que conferir.
        if (!semSinal(motivo)) mostrar(await chamar(`${NUCLEO}meus`).catch(() => undefined));
        throw motivo;
      } finally {
        setFazendo('');
      }
    });

  const atual = meus?.emitentes.find((x) => x.emitente === escolhido) ?? meus?.emitentes[0];
  // A resposta que chega depois de trocar de cliente ou de mês não aparece no lugar errado.
  const documentos = lidos && lidos.emitente === atual?.emitente && lidos.mes === mes ? lidos.lista : undefined;
  const chaveNova = nova && nova.acesso === atual?.name ? nova.chave : '';
  const escolher = (emitente: string) => {
    setEscolhido(emitente);
    setLidos(undefined);
    setNova(undefined);
  };
  const consulta = (acao: string, campos: Record<string, string>) =>
    `${LER}${acao}?${new URLSearchParams({ emitente: atual?.emitente ?? '', ...campos })}`;
  const baixar = (acao: string, campos: Record<string, string>, nome: string, tipo: string) =>
    agir(async () => {
      if ((await compartilhar(`/api/method/${consulta(acao, campos)}`, nome, tipo, false, false)) === 'baixado') setAviso(`${nome} baixado.`);
    }, 'Preparando o arquivo.');
  const criarChave = () =>
    agir(async () => {
      const { chave, ...resto } = await chamar(`${NUCLEO}criar_chave`, { acesso: atual?.name, vence_em: virar(venceEm.trim(), '/', '-') });
      mostrar(resto);
      setNova({ acesso: atual!.name, chave });
      setVenceEm('');
    });
  const area = (globalThis.navigator as Navigator | undefined)?.clipboard; // só no navegador

  return (
    <Tela>
      <View style={{ gap: 6 }}>
        <Titulo>Sou contador</Titulo>
        <Texto apoio>Você pode ver e baixar. Não pode emitir, corrigir nem cancelar.</Texto>
      </View>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={erro ? '' : aviso} />
      <Aviso tom="info" texto={fazendo} />
      {!meus && !erro && <Carregando oque="Buscando os seus clientes"><OssoPlaca><OssoLinhas n={3} /></OssoPlaca></Carregando>}
      {!meus && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => umaVez(ler)} />}
      {meus?.convites.map((c, i) => (
        <Placa key={c.name} viva={i === 0} titulo="Convite">
          <Texto viva={i === 0}>{`${c.razao_social} convidou você para ver os documentos fiscais dele.`}</Texto>
          <Botao e={botoes} viva={i === 0} secundario={i > 0} texto={`Aceitar o convite de ${c.razao_social}`} ocupado={ocupado} acao={() => agir(async () => mostrar(await chamar(`${NUCLEO}aceitar`, { acesso: c.name })))} />
        </Placa>
      ))}
      {!!meus && !atual && !meus.convites.length && (
        <Placa titulo="Nenhum cliente convidou você ainda">
          <Texto>Quem convida é o cliente, no aplicativo dele. Peça o convite com o seu CPF e o e-mail que você usa para entrar.</Texto>
        </Placa>
      )}

      {!!meus && !!atual && (
        <>
          <Placa titulo="Clientes que convidaram você">
            <Clientes emitentes={meus.emitentes} atual={atual} escolher={escolher} />
          </Placa>

          <Placa titulo={`Documentos de ${atual.razao_social}`}>
            <View style={estilo.formulario}>
              <Campo e={botoes} rotulo="Mês (MM/AAAA)" valor={digitado} mudar={(v) => { setDigitado(v); setLidos(undefined); }} />
            </View>
            <View style={estilo.botoes}>
              <Botao e={botoes} secundario icone="search" texto="Ver os documentos do mês" ocupado={ocupado} acao={() => agir(async () => setLidos({ emitente: atual.emitente, mes, lista: await chamar(consulta('documentos', { mes })) }), 'Buscando os documentos.')} />
              <Botao e={botoes} secundario icone="download" texto="Baixar o ZIP dos XML" ocupado={ocupado} acao={() => baixar('zip_do_mes', { mes }, `documentos-${mes}.zip`, 'application/zip')} />
              <Botao e={botoes} secundario icone="download" texto="Baixar a planilha do mês" ocupado={ocupado} acao={() => baixar('relacao_do_mes', { mes }, `documentos-${mes}.xlsx`, PLANILHA)} />
            </View>
            {!!documentos && <Text role="heading" aria-level={3} style={e.forte}>{`${documentos.length === 1 ? '1 documento' : `${documentos.length} documentos`} em ${porExtenso(mes)}`}</Text>}
            {documentos?.length === 0 && <Texto>Nenhum documento autorizado neste mês. Escolha outro mês.</Texto>}
            {!!documentos?.length && (
              <Documentos
                lista={documentos}
                ocupado={ocupado}
                xml={(d) => baixar('baixar', { chave: d.chave, formato: 'xml' }, `${d.tipo.replace('-', '')}-${d.chave}.xml`, 'application/xml')}
                pdf={(d) => baixar('baixar', { chave: d.chave, formato: 'pdf' }, `${PDF[d.tipo]}-${d.chave}.pdf`, 'application/pdf')}
              />
            )}
          </Placa>

          <Placa titulo="Chave de API">
            <Texto>{`Para o seu sistema baixar os documentos de ${atual.razao_social}, só leitura. A chave para de valer na data que você marcar ou quando o cliente retirar o acesso.`}</Texto>
            {!!chaveNova && (
              <View style={estilo.nova}>
                <Text role="alert" style={e.forte}>Copie agora e guarde num lugar seguro: esta chave não aparece de novo.</Text>
                <Text selectable style={[e.texto, estilo.chave]}>{chaveNova}</Text>
                <View style={estilo.botoes}>
                  {!!area && <Botao e={botoes} secundario icone="copy" texto="Copiar a chave" ocupado={ocupado} acao={() => agir(async () => { await area.writeText(chaveNova); setAviso('Chave copiada. Guarde num lugar seguro.'); })} />}
                  <Botao e={botoes} secundario texto="Já guardei a chave" acao={() => setNova(undefined)} />
                </View>
              </View>
            )}
            {!!atual.chaves.length && (
              <Lista>
                {atual.chaves.map((c) => (
                  <View key={c.name} style={e.entre}>
                    <View style={e.divideLinha}>
                      <Texto>{`Chave terminada em ${c.final}, vale até ${virar(c.vence_em, '-', '/')}.`}</Texto>
                    </View>
                    <Botao
                      e={pequeno}
                      secundario
                      texto="Revogar"
                      nome={`Revogar a chave terminada em ${c.final}`}
                      ocupado={ocupado}
                      acao={() => agir(async () => { mostrar(await chamar(`${NUCLEO}revogar_chave`, { chave: c.name })); setNova(undefined); })}
                    />
                  </View>
                ))}
              </Lista>
            )}
            <View style={estilo.formulario}>
              <Campo e={botoes} rotulo="Vale até (DD/MM/AAAA)" valor={venceEm} mudar={setVenceEm} />
              <Botao e={botoes} secundario icone="key-round" texto="Criar chave de API" ocupado={ocupado} acao={criarChave} />
            </View>
          </Placa>
        </>
      )}
    </Tela>
  );
}

const nomeDo = (x: Emitente) => `${x.razao_social} (${documento(x.documento)})`;

/** Um cliente por vez: tabela no computador, lista no celular. */
function Clientes({ emitentes, atual, escolher }: { emitentes: Emitente[]; atual: Emitente; escolher: (emitente: string) => void }) {
  if (!useLargo())
    return <Escolha e={daEscolha} rotulo="Cliente" opcoes={Object.fromEntries(emitentes.map((x) => [x.emitente, nomeDo(x)]))} valor={atual.emitente} mudar={escolher} />;
  return (
    <View role="radiogroup" aria-label="Cliente">
      <View style={[estilo.linha, estilo.cabeca]}>
        <View style={estilo.bolinha} />
        {([['Cliente', estilo.larga], ['CNPJ ou CPF', estilo.media], ['Chaves de API', estilo.media]] as const).map(([nome, coluna]) => <Text key={nome} style={[e.apoio, e.cabecaTabela, coluna]}>{nome}</Text>)}
      </View>
      {emitentes.map((x) => {
        const marcado = x.emitente === atual.emitente;
        return (
          <Pressable key={x.emitente} role="radio" aria-checked={marcado} aria-label={`${nomeDo(x)}, ${x.chaves.length || 'nenhuma'} ${x.chaves.length > 1 ? 'chaves' : 'chave'} de API`} onPress={() => escolher(x.emitente)} style={[estilo.linha, e.fio]}>
            <View style={[estilo.bolinha, estilo.contorno, marcado && estilo.marcada]}>{marcado ? <View style={estilo.miolo} /> : null}</View>
            <Text style={[e.forte, estilo.larga]}>{x.razao_social}</Text>
            <Text style={[e.texto, e.numero, estilo.media]}>{documento(x.documento)}</Text>
            <Text style={[e.texto, estilo.media]}>{x.chaves.length || 'Nenhuma'}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

type Baixar = (d: Documento) => void;
/** Os documentos do mês: tabela no computador, lista no celular. */
function Documentos({ lista, ocupado, xml, pdf }: { lista: Documento[]; ocupado: boolean; xml: Baixar; pdf: Baixar }) {
  const largo = useLargo();
  const arquivos = (d: Documento) => (
    <View style={estilo.botoes}>
      <Botao e={largo ? comoLink : pequeno} secundario texto="Baixar XML" nome={`Baixar XML: ${d.tipo} ${d.numero}`} ocupado={ocupado} acao={() => xml(d)} />
      {!!PDF[d.tipo] && d.situacao !== 'Cancelado' && <Botao e={largo ? comoLink : pequeno} secundario texto="Baixar PDF" nome={`Baixar PDF: ${d.tipo} ${d.numero}`} ocupado={ocupado} acao={() => pdf(d)} />}
    </View>
  );
  if (!largo)
    return (
      <Lista>
        {lista.map((d) => (
          <View key={d.chave} style={{ gap: 10 }}>
            <Situacao situacao={NA_LISTA[d.situacao] ?? 'Encerrada'} texto={`${d.tipo} ${d.numero}, série ${d.serie}: ${d.situacao}. ${d.origem_municipio}/${d.origem_uf} a ${d.destino_municipio}/${d.destino_uf}.`} />
            {arquivos(d)}
          </View>
        ))}
      </Lista>
    );
  return (
    <View role="table" aria-label="Documentos do mês">
      <View role="row" style={[estilo.linha, estilo.cabeca]}>
        {([['Documento', estilo.curta], ['Trajeto', estilo.larga], ['Autorizado em', estilo.curta], ['Situação', estilo.selo], ['Arquivos', estilo.arquivos]] as const).map(([nome, coluna]) => <Text key={nome} role="columnheader" style={[e.apoio, e.cabecaTabela, coluna]}>{nome}</Text>)}
      </View>
      {lista.map((d) => (
        <View key={d.chave} role="row" style={[estilo.linha, e.fio]}>
          <View role="cell" style={estilo.curta}>
            <Text style={e.forte}>{`${d.tipo} ${d.numero}`}</Text>
            <Texto apoio>{`Série ${d.serie}`}</Texto>
          </View>
          <Text role="cell" style={[e.texto, estilo.larga]}>{`${d.origem_municipio}/${d.origem_uf} a ${d.destino_municipio}/${d.destino_uf}`}</Text>
          <Text role="cell" style={[e.texto, e.numero, estilo.curta]}>{data(d.autorizado_em)}</Text>
          <View role="cell" style={estilo.selo}><Selo texto={d.situacao} tom={NA_TABELA[d.situacao] ?? 'neutro'} icone={d.situacao === 'Cancelado' ? 'ban' : undefined} /></View>
          <View role="cell" style={estilo.arquivos}>{arquivos(d)}</View>
        </View>
      ))}
    </View>
  );
}

const pequeno = { ...botoes, botaoSecundario: [botoes.botaoSecundario, { minHeight: alvo.minimo, paddingHorizontal: 16, paddingVertical: 8 }] };
const estilo = StyleSheet.create({
  formulario: { gap: 14, width: '100%', maxWidth: 480 },
  botoes: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 12, rowGap: 8 },
  nova: { gap: 12, borderLeftWidth: 4, borderColor: cor.acao, paddingLeft: 12 },
  chave: { borderRadius: raio.campo, backgroundColor: cor.placa2, paddingHorizontal: 16, paddingVertical: 12 },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 16, minHeight: 56, paddingVertical: 6 },
  cabeca: { minHeight: 0, paddingTop: 0 },
  larga: { flex: 1, minWidth: 0 },
  media: { width: 220 },
  curta: { width: 116 },
  selo: { width: 142 },
  arquivos: { width: 216 },
  bolinha: { width: 26, height: 26, borderRadius: raio.redondo, alignItems: 'center', justifyContent: 'center' },
  contorno: { borderWidth: 2, borderColor: cor.tinta2 },
  marcada: { borderColor: cor.acao, backgroundColor: cor.acao },
  miolo: { width: 10, height: 10, borderRadius: raio.redondo, backgroundColor: cor.sobreAcao },
  link: { minHeight: alvo.minimo, justifyContent: 'center' },
  textoDoLink: { ...e.forte, color: cor.acao, textDecorationLine: 'underline' },
});
const comoLink = { ...botoes, botaoSecundario: estilo.link, textoSecundario: estilo.textoDoLink };
