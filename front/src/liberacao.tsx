import { useEffect, useState, type ReactNode } from 'react';
import { Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar, naFila } from './api';
import { cadastroMudou } from './para-emitir';
import { CampoEstado } from './cidade';
import { Bloco, Carregando, OssoDados, OssoSelo } from './carregando';
import { Botao } from './componentes';
import { Dados, dataHora, LinhaDoTempo, PassoNumerado, Selo, type Tom } from './pecas';
import { estado, noEstado } from './ufs';
import { alvo, cor, letra, raio, tamanho } from './tema';
import { porque } from './mensagem';

// Formato de rota.emissor.liberacao.estado (rota/emissor/test_liberacao.py).
export type PassoDaUF = { uf: string; link: string; passos: string[]; fonte: string; fonte_em: string };
export type Liberacao = {
  situacao: string | null;
  liberado: boolean;
  uf: string | null;
  passo_a_passo: PassoDaUF | null;
  pede_confirmacao: boolean;
  aviso: string | null;
  de_novo: boolean;
  testada_em?: string | null;
};

const COR = cor.acao;

// O passo a passo do credenciamento da UF, na Nota (rejeição 203) e em Documentos.
export function PassoDaUFBloco(props: { dados: Liberacao; aoConfirmar?: () => void }) {
  const { dados, aoConfirmar } = props;
  const passo = dados.passo_a_passo;
  if (!passo) return null;
  return (
    <View style={estilos.bloco}>
      <Text style={estilos.texto}>
        {dados.de_novo
          ? `A SEFAZ recusou o CT-e ${noEstado(passo.uf)}: o CNPJ ainda não está credenciado lá. A sua Nota está guardada. Faça os passos abaixo:`
          : `Para emitir CT-e ${noEstado(passo.uf)}, o CNPJ precisa estar credenciado na SEFAZ do estado. Faça os passos abaixo:`}
      </Text>
      <View style={{ gap: 14, marginBottom: 14 }}>
        {passo.passos.map((p, i) => <PassoNumerado key={p} numero={i + 1} titulo={p} />)}
      </View>
      <Pressable role="link" aria-label={`Abrir o site da SEFAZ (${estado(passo.uf)})`} style={estilos.botaoSecundario} onPress={() => Linking.openURL(passo.link)}>
        <Text style={estilos.textoSecundario}>{`Abrir o site da SEFAZ (${estado(passo.uf)})`}</Text>
      </Pressable>
      <Text style={estilos.fonte}>{`Fonte: ${passo.fonte}`}</Text>
      {dados.aviso ? <Text style={estilos.texto}>{dados.aviso}</Text> : null}
      {dados.pede_confirmacao && aoConfirmar ? <Botao e={estilos} texto="Já estou liberado" acao={aoConfirmar} /> : null}
    </View>
  );
}

// Logo depois de enviar o certificado: o app consulta a SEFAZ da UF e diz se o CNPJ já pode emitir CT-e.
// Em Documentos a UF vem do Endereço; na Empresa, que não tem Endereço, a pessoa digita aqui (pedirUf).
export function LiberacaoDoCNPJ(props: { uf?: string | null; pedirUf?: boolean; semTitulo?: boolean; cnpj?: string; aoMudar?: (dados: Liberacao | undefined, testando: boolean, lido: boolean) => void; liberado?: ReactNode }) {
  const [dados, setDados] = useState<Liberacao>();
  const [erro, setErro] = useState('');
  const [digitada, setDigitada] = useState('');
  const [testando, setTestando] = useState(false);
  const [lido, setLido] = useState(false);
  const uf = props.pedirUf ? digitada || dados?.uf : props.uf;
  useEffect(() => {
    chamar('rota.emissor.liberacao.minha').then(setDados, () => undefined).finally(() => setLido(true));
  }, []);
  useEffect(() => props.aoMudar?.(dados, testando, lido), [dados, testando, lido]); // o título da tela diz a situação
  const agir = (metodo: string, corpo?: Record<string, unknown>) => {
    setTestando(true);
    return (metodo.endsWith('testar_cnpj') ? naFila : chamar)(metodo, corpo ?? {}) // o teste abre o A1, no worker
      .then((novo) => { setErro(''); setDados(novo); cadastroMudou(); }, (e) => setErro(porque(e)))
      .finally(() => setTestando(false));
  };
  const liberado = Boolean(dados?.liberado);
  // Estado leva cor, ícone e palavra: em Documentos o selo abre a placa (a Empresa mantém só o texto).
  const selo: [string, Tom] | null = testando ? ['Testando', 'info'] : liberado ? ['Liberado', 'ok'] : dados?.situacao === 'Não liberado' || dados?.passo_a_passo ? ['Pendente', 'aviso'] : null;
  if (testando && props.aoMudar) {
    return (
      <LinhaDoTempo
        passos={[
          { titulo: 'Certificado lido', sub: props.cnpj, estado: 'feito' },
          { titulo: uf ? `Consultando a SEFAZ ${noEstado(uf)}` : 'Consultando a SEFAZ', sub: 'Se o estado não responder, você pode tentar depois.', estado: 'agora' },
          { titulo: 'Resposta', sub: 'Aparece aqui e fica guardada em Eu.', estado: 'depois' },
        ]}
      />
    );
  }
  // Antes da resposta, a tela dizia "Peça a liberação" a quem já tem.
  if (!lido && props.semTitulo) return <Carregando oque="Buscando a liberação no estado" vao={14}><OssoSelo /><OssoDados n={3} /><Bloco /></Carregando>;
  return (
    <View style={[estilos.bloco, props.semTitulo && { marginTop: 0 }]}>
      {/* Em Documentos a Placa já traz o título. */}
      {props.semTitulo ? null : <Text style={estilos.titulo}>Teste do CNPJ no seu estado</Text>}
      {props.semTitulo && selo ? <View style={estilos.selo}><Selo texto={selo[0]} tom={selo[1]} /></View> : null}
      {props.semTitulo && liberado && dados?.uf ? (
        <Dados linhas={[...(props.cnpj ? [['CNPJ', props.cnpj] as [string, string]] : []), ['Estado', estado(dados.uf)], ['Vale para', `Emissão ${noEstado(dados.uf)}`], ...(dados.testada_em ? [['Testado em', dataHora(dados.testada_em)] as [string, string]] : [])]} />
      ) : null}
      {/* Na tela própria, o título já diz se liberou; o texto fica para quando falta o endereço. */}
      {props.aoMudar && (liberado || uf) ? null : <Text style={estilos.texto}>
        {liberado
          ? `O CNPJ está liberado para emitir CT-e ${noEstado(dados!.uf!)}.`
          : props.pedirUf
            ? 'Confira se o CNPJ já pode emitir CT-e. Escolha o estado do estabelecimento e teste.'
            : 'Confira se o seu CNPJ já pode emitir CT-e. Escolha a cidade do estabelecimento (em Endereço) e salve antes de testar.'}
      </Text>}
      {liberado && props.liberado ? <View style={estilos.principal}>{props.liberado}</View> : null}
      {props.pedirUf ? <CampoEstado e={estilos} rotulo="Estado do estabelecimento" valor={uf} mudar={setDigitada} /> : null}
      {dados?.situacao === 'Sem informação' ? <Text style={estilos.texto}>Não conseguimos confirmar com a SEFAZ.</Text> : null}
      {dados?.situacao === 'Não liberado' ? <Text style={estilos.texto}>A SEFAZ diz que o CNPJ ainda não está credenciado.</Text> : null}
      {dados ? <PassoDaUFBloco dados={dados} aoConfirmar={() => agir('rota.emissor.liberacao.confirmar')} /> : null}
      {!!erro && <Text role="alert" style={estilos.erro}>{erro}</Text>}
      <Botao e={estilos} secundario={!!dados?.situacao && !(props.aoMudar && !liberado)} texto={dados?.situacao ? 'Testar de novo' : 'Testar o meu CNPJ'} acao={() => agir('rota.emissor.liberacao.testar_cnpj', uf ? { uf } : {})} />
    </View>
  );
}

const estilos = StyleSheet.create({
  principal: { marginTop: 12, marginBottom: 12 },
  bloco: { width: '100%', marginTop: 8 },
  titulo: { fontFamily: letra.titulo, fontSize: tamanho.titulo, fontWeight: letra.pesoTitulo, marginBottom: 8, color: cor.tinta },
  selo: { alignSelf: 'flex-start', marginBottom: 12 },
  texto: { fontFamily: letra.texto, fontSize: tamanho.texto, lineHeight: 26, marginBottom: 12, color: cor.tinta },
  fonte: { fontFamily: letra.texto, fontSize: tamanho.apoio, color: cor.tinta2, marginBottom: 12 },
  erro: { fontFamily: letra.texto, fontSize: tamanho.apoio, fontWeight: '700', color: cor.erro, marginBottom: 12 },
  campo: { width: '100%', marginBottom: 12 },
  rotulo: { fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700', color: cor.tinta, marginBottom: 6 },
  entrada: { minHeight: alvo.botao, backgroundColor: cor.placa, color: cor.tinta, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, paddingVertical: 12, paddingHorizontal: 16, fontFamily: letra.texto, fontSize: tamanho.texto },
  botao: { width: '100%', backgroundColor: COR, minHeight: alvo.botao, justifyContent: 'center', borderRadius: raio.botao, paddingVertical: 10, paddingHorizontal: 24, alignItems: 'center', marginVertical: 6 },
  textoBotao: { color: cor.sobreAcao, fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700' },
  botaoSecundario: { width: '100%', minHeight: alvo.botao, justifyContent: 'center', borderRadius: raio.botao, borderWidth: 2, borderColor: cor.controle, paddingVertical: 10, paddingHorizontal: 24, alignItems: 'center', marginVertical: 6 },
  textoSecundario: { color: cor.tinta, fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700' },
});
