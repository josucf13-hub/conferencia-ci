// Cidade, estado e caminho: a pessoa escolhe, não digita. A lista do IBGE vai no app (28 KB no ar) e funciona sem internet;
// o servidor confere de novo ao salvar (rota/nucleo/municipios.py).
import { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { Campo, estilos } from './componentes';
import { Icone } from './icone';
import lista from './municipios.json';
import { Achado } from './pecas';
import { alvo, cor, letra, raio, tamanho } from './tema';
import { estado, UFS } from './ufs';

type Estilos = Parameters<typeof Campo>[0]['e'];
export type Tocavel = { focus?: () => void; contains?: (x: unknown) => boolean };

// As divisas de rota/emissor/dfe.py (_DIVISAS): o MDF-e só aceita estados vizinhos em sequência.
export const DIVISAS: Record<string, string> = {
  AC: 'AM RO', AL: 'BA PE SE', AM: 'AC MT PA RO RR', AP: 'PA', BA: 'AL ES GO MG PE PI SE TO', CE: 'PB PE PI RN', DF: 'GO MG', ES: 'BA MG RJ',
  GO: 'BA DF MG MS MT TO', MA: 'PA PI TO', MG: 'BA DF ES GO MS RJ SP', MS: 'GO MG MT PR SP', MT: 'AM GO MS PA RO TO', PA: 'AM AP MA MT RR TO',
  PB: 'CE PE RN', PE: 'AL BA CE PB PI', PI: 'BA CE MA PE TO', PR: 'MS SC SP', RJ: 'ES MG SP', RN: 'CE PB', RO: 'AC AM MT', RR: 'AM PA', RS: 'SC',
  SC: 'PR RS', SE: 'AL BA', SP: 'MG MS PR RJ', TO: 'BA GO MA MT PA PI',
};

/** Sem acento, sem maiúscula, e com qualquer aspa ou hífen valendo espaço: a mesma regra de municipios.py. */
export const chaveDe = (nome: string) =>
  nome.replace(/['’‘`´-]/g, ' ').normalize('NFD').replace(/[^\x20-\x7e]/g, '').toLowerCase().split(' ').filter(Boolean).join(' ');

type Cidade = { chave: string; nome: string; ufs: string[] };
let tabela: Map<string, Cidade> | undefined;
/** Uma entrada por nome, com os estados que o têm. Montada no primeiro uso. */
function cidades() {
  if (tabela) return tabela;
  tabela = new Map();
  for (const uf of UFS) {
    for (const nome of (lista as Record<string, string>)[uf].split(';')) {
      const chave = chaveDe(nome);
      const igual = tabela.get(chave);
      if (igual) igual.ufs.push(uf);
      else tabela.set(chave, { chave, nome, ufs: [uf] });
    }
  }
  return tabela;
}

/** Até 6 cidades com o texto no nome, as da `uf` primeiro. Sem nenhuma, encurta o texto: acha a certa com o fim errado. */
function parecidas(texto: string, uf?: string | null): Cidade[] {
  const exata = cidades().has(texto);
  for (let parte = texto; parte.length >= 3; parte = parte.slice(0, -1)) {
    const achadas = [...cidades().values()].filter((c) => (exata ? c.chave !== texto && c.chave.startsWith(texto) : c.chave.includes(parte)));
    const ordem = (c: Cidade) => (uf && c.ufs.includes(uf) ? 0 : 2) + (c.chave.startsWith(parte) ? 0 : 1);
    if (achadas.length || exata) return achadas.sort((a, b) => ordem(a) - ordem(b) || a.nome.length - b.nome.length || a.nome.localeCompare(b.nome)).slice(0, 6);
  }
  return [];
}

/** A resposta já dada, num toque para trocar. Sem `texto`, a pergunta fechada: o toque abre as opções. */
export function Escolhido({ rotulo, texto, trocar, e = estilos, caixa }: { rotulo: string; texto?: string; trocar: () => void; e?: Estilos; caixa?: (x: Tocavel | null) => void }) {
  return (
    <View style={e!.campo}>
      <Text style={e!.rotulo ?? e!.texto}>{rotulo}</Text>
      <Pressable ref={caixa as never} role="button" aria-label={texto ? `${rotulo}: ${texto}. Trocar` : `${rotulo}: escolher`} onPress={trocar} style={[estilo.escolhido, !texto && estilo.fechado]}>
        <Text style={[estilo.texto, !texto && { color: cor.tinta2 }]}>{texto || 'Escolher'}</Text>
        {texto ? <Text style={estilo.trocar}>Trocar</Text> : <Icone nome="chevron-down" cor={cor.tinta2} />}
      </Pressable>
    </View>
  );
}

function Estados({ rotulo, ufs, valor, escolher, e = estilos }: { rotulo: string; ufs: string[]; valor?: string | null; escolher: (uf: string) => void; e?: Estilos }) {
  return (
    <View role="radiogroup" aria-label={rotulo} style={e!.campo}>
      <Text style={e!.rotulo ?? e!.texto}>{rotulo}</Text>
      <View style={estilo.varios}>
        {UFS.filter((uf) => ufs.includes(uf)).map((uf) => (
          <Pressable key={uf} role="radio" aria-label={estado(uf)} aria-checked={valor === uf} onPress={() => escolher(uf)} style={[estilo.estado, valor === uf && estilo.marcado]}>
            <Text style={estilo.texto}>{estado(uf)}</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const Erro = ({ texto }: { texto?: string }) => (texto ? <Text role="alert" style={estilos.erro}>{texto}</Text> : null);

/** Uma cidade que a Nota já tem, oferecida no campo vazio. `de`: de onde ela veio. */
export type Sugestao = { municipio?: string | null; uf?: string | null; de: string };

/** A cidade e o estado dela, juntos: `mudar` recebe os dois, e o estado só vai quando não há dúvida. */
export function CampoCidade(props: { rotulo: string; valor?: string | null; uf?: string | null; mudar: (municipio: string, uf: string) => void; erro?: string; e?: Estilos; sugestoes?: Sugestao[] }) {
  const { rotulo, valor, mudar, erro, e } = props;
  const [texto, setTexto] = useState<string>(); // o que está sendo digitado; sem ele, vale o guardado
  const [saiu, setSaiu] = useState(false);
  const espera = useRef<ReturnType<typeof setTimeout>>(undefined);
  const caixa = useRef<Tocavel>(null);
  const focar = useRef(false);
  useEffect(() => () => clearTimeout(espera.current), []);

  const digitado = chaveDe(texto ?? valor ?? '');
  const achada = cidades().get(digitado);
  const uf = (props.uf || (achada?.ufs.length === 1 ? achada.ufs[0] : '')).toUpperCase(); // rascunho antigo, só com a cidade
  const certa = achada?.ufs.includes(uf) ? achada : undefined;
  const escolher = (c: Cidade, estado?: string) => {
    clearTimeout(espera.current);
    focar.current = Boolean(estado);
    setTexto(estado ? undefined : c.nome);
    setSaiu(false);
    mudar(c.nome, estado ?? '');
  };
  if (texto === undefined && certa && !erro) {
    const pronta = (x: Tocavel | null) => {
      if (x && focar.current) x.focus?.(); // o campo sumiu com o toque: o foco vai para a resposta
      focar.current = false;
    };
    return <Escolhido e={e} rotulo={rotulo} texto={`${certa.nome} (${uf})`} caixa={pronta} trocar={() => setTexto('')} />;
  }
  // O toque na lista também tira o foco do campo: espera por ele antes de mexer na tela.
  const sair = () => {
    clearTimeout(espera.current);
    espera.current = setTimeout(() => {
      setSaiu(true);
      if (certa && texto !== undefined && texto !== '') mudar(certa.nome, uf);
      if (certa || texto === '') setTexto(undefined);
    }, 150);
  };
  const mostrar = digitado.length >= 3 ? parecidas(digitado, uf) : [];
  const prontas = digitado ? [] : (props.sugestoes ?? []).flatMap((s) => {
    const c = cidades().get(chaveDe(s.municipio ?? ''));
    return c?.ufs.includes(s.uf ?? '') ? [{ c, uf: s.uf!, de: s.de }] : [];
  }).filter((s, i, todas) => todas.findIndex((x) => x.c === s.c && x.uf === s.uf) === i);
  const semUf = achada && !certa ? achada : undefined;
  const falta = digitado && !achada && (saiu || texto === undefined) ? 'Não achamos esta cidade. Escolha uma da lista.' : erro;
  return (
    <View ref={caixa as never}>
      <Campo
        e={e}
        rotulo={rotulo}
        valor={texto ?? valor}
        mudar={(v) => {
          const c = cidades().get(chaveDe(v));
          setTexto(v);
          setSaiu(false);
          mudar(v, c?.ufs.length === 1 ? c.ufs[0] : '');
        }}
        autoFocus={texto === '' && Boolean(certa || valor)}
        autoCorrect={false}
        {...(falta ? { 'aria-invalid': true } : null)}
        onBlur={(ev) => {
          const foi = (ev?.nativeEvent as { relatedTarget?: unknown } | undefined)?.relatedTarget;
          if (!(foi && caixa.current?.contains?.(foi))) sair();
        }}
      />
      {semUf ? <Estados e={e} rotulo={`Em qual estado fica ${semUf.nome}?`} ufs={semUf.ufs} escolher={(estado) => escolher(semUf, estado)} /> : null}
      <View style={prontas.length + mostrar.length ? estilos.achados : undefined}>
        {prontas.map((s) => (
          <Achado key={`${s.c.chave}${s.uf}`} icone="map-pin" texto={`${s.c.nome} (${s.uf})`} sub={s.de} acao={() => escolher(s.c, s.uf)} />
        ))}
        {mostrar.map((c) => (
          <Achado key={c.chave} icone="map-pin" texto={c.ufs.length > 1 ? `${c.nome}, em ${c.ufs.length} estados` : `${c.nome} (${c.ufs[0]})`} acao={() => escolher(c, c.ufs.length > 1 ? undefined : c.ufs[0])} />
        ))}
      </View>
      <Erro texto={falta} />
    </View>
  );
}

/** O estado, sempre de uma lista. */
export function CampoEstado({ rotulo, valor, mudar, erro, e }: { rotulo: string; valor?: string | null; mudar: (uf: string) => void; erro?: string; e?: Estilos }) {
  const [trocando, setTrocando] = useState(false);
  const uf = (valor ?? '').toUpperCase();
  return (
    <>
      {trocando ? (
        <Estados e={e} rotulo={rotulo} ufs={UFS} valor={uf} escolher={(novo) => (setTrocando(false), mudar(novo))} />
      ) : (
        <Escolhido e={e} rotulo={rotulo} texto={UFS.includes(uf) ? `${estado(uf)} (${uf})` : undefined} trocar={() => setTrocando(true)} />
      )}
      <Erro texto={erro} />
    </>
  );
}

/** Os estados entre a origem e o destino, um vizinho por vez. `paradas`: os de coleta e descarga, por onde o caminho tem de passar. `valor` como o servidor guarda: "MG, RJ". */
export function Caminho({ origem, destino, paradas = [], valor, mudar, erro, e = estilos }: { origem?: string | null; destino?: string | null; paradas?: string[]; valor?: string | null; mudar: (v: string) => void; erro?: string; e?: Estilos }) {
  const [de, ate] = [origem, destino].map((x) => (x ?? '').toUpperCase());
  const meio = (valor ?? '').toUpperCase().match(/[A-Z]{2}/g) ?? [];
  const rota = [de, ...meio];
  const vizinhos = (DIVISAS[rota[rota.length - 1]] ?? '').split(' ');
  const faltam = [...new Set(paradas.map((uf) => uf.toUpperCase()))].filter((uf) => UFS.includes(uf) && uf !== ate && !rota.includes(uf));
  const inteiro = !faltam.length && rota.every((uf, i) => !i || DIVISAS[rota[i - 1]]?.split(' ').includes(uf)) && (vizinhos.includes(ate) || rota[rota.length - 1] === ate);
  const doApp = !meio.length && !inteiro; // o servidor põe o caminho com menos estados ao salvar (nota.py, _percurso_sugerido)
  const [mudando, setMudando] = useState(false);
  if (!UFS.includes(de) || !UFS.includes(ate)) return null;
  const aberto = mudando || Boolean(erro) || (!inteiro && !doApp);
  return (
    <View style={e!.campo}>
      <Text style={e!.rotulo ?? e!.texto}>Estados por onde você passa</Text>
      <Text style={[estilo.texto, { marginBottom: 8 }]}>{aberto ? rota.join(', ') : doApp ? `De ${de} a ${ate}, ${faltam.length ? `passando por ${faltam.join(', ')}, ` : ''}pelo caminho com menos estados. O app preenche quando você conferir.` : [...new Set([...rota, ate])].join(', ')}</Text>
      {aberto ? (
        <Estados
          e={e}
          rotulo={`Depois de ${estado(rota[rota.length - 1])}, por qual estado você passa?`}
          ufs={vizinhos.filter((uf) => faltam.length || uf === ate || !rota.includes(uf))} // com parada faltando, pode voltar por onde já passou
          escolher={(uf) => (uf === ate && !faltam.length ? (setMudando(false), mudar(meio.join(', '))) : (setMudando(true), mudar([...meio, uf].join(', '))))}
        />
      ) : null}
      {aberto && !meio.length ? null : (
        <Pressable role="button" aria-label={aberto ? 'Começar o caminho de novo' : 'Mudar o caminho'} onPress={() => (setMudando(true), mudar(''))} style={estilo.mudar}>
          <Text style={estilo.trocar}>{aberto ? 'Começar de novo' : 'Mudar o caminho'}</Text>
        </Pressable>
      )}
      <Erro texto={erro} />
    </View>
  );
}

const estilo = StyleSheet.create({
  escolhido: {
    minHeight: alvo.botao, flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', columnGap: 12,
    borderWidth: 2, borderColor: cor.linha, borderRadius: raio.campo, paddingVertical: 12, paddingHorizontal: 16, backgroundColor: cor.placa2,
  },
  fechado: { borderColor: cor.controle, backgroundColor: cor.placa }, // como um campo vazio
  texto: { flexShrink: 1, maxWidth: '100%', fontFamily: letra.texto, fontSize: tamanho.texto, color: cor.tinta },
  trocar: { fontFamily: letra.texto, fontSize: tamanho.apoio, fontWeight: '700', color: cor.acao, textDecorationLine: 'underline' },
  mudar: { alignSelf: 'flex-start', minHeight: alvo.minimo, justifyContent: 'center' },
  varios: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  estado: { minHeight: alvo.minimo, justifyContent: 'center', borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, paddingHorizontal: 14, paddingVertical: 8 },
  marcado: { borderColor: cor.acao, backgroundColor: cor.acaoFundo },
});
