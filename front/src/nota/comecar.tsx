// O começo da Nota nova: o código de barras da DANFE primeiro, a foto logo embaixo, os outros jeitos no fim e, depois
// da leitura, o que o app achou. O formulário só abre depois disso, ou quando a pessoa escolhe preencher à mão.
import { useEffect, useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';

import { SemSessao } from '../api';
import { Botao, Campo } from '../componentes';
import { conferirChave, conferirNoAparelho, escolherELerArquivo, fotografarELer, NaoSubiu, pegarDanfe, type Conferencia, type Duvida, type Ler } from '../danfe';
import { emNumero } from '../dinheiro';
import { Aviso, botoes, Coluna, Dados, Duas, e, Lembretes, LinhaLink, Lista, Placa, real, Texto, useLargo } from '../pecas';
import { useSemSinal } from '../sinal';
import { LeitorDaDanfe } from '../leitor';
import { leitorNoAparelho } from '../leitor-danfe';
import { SoltarDanfe } from '../soltar-danfe';
import { anima, cor, raio } from '../tema';
import { QualChave, type Agir } from './comum';
import { AbrirOutraNota, type Formulario } from './formulario';
import { NaoLidos } from './nao-lidos';
import { porque } from '../mensagem';
import * as br from '../formatos';

export type Fase = 'danfe' | 'codigo' | 'duvida' | 'lendo' | 'ruim' | 'naoSubiu' | 'lida' | 'formulario';
const PROCURA = ['Quem manda', 'Quem recebe', 'Produto', 'Peso', 'Valor da mercadoria', 'NF-e'];

/** O título da tela em cada fase. */
export function chamadaDaFase(fase: Fase, f: Formulario): [string, string?] {
  if (fase === 'codigo') return ['Código lido', 'Agora tire uma foto da folha inteira.'];
  if (fase === 'duvida') return ['Confira a chave', 'A NF-e só entra na Nota com a chave certa.'];
  if (fase === 'lendo') return ['Lendo a DANFE', 'Você vai conferir tudo antes de emitir.'];
  if (fase === 'naoSubiu') return ['A foto não subiu', 'Tente de novo ou mande de outro jeito.'];
  if (fase === 'ruim') return ['Não deu para ler a DANFE', 'Tire outra foto ou mande de outro jeito.'];
  if (fase === 'lida') {
    const n = achados(f).length;
    return [n === 1 ? 'Achamos 1 informação' : `Achamos ${n} informações`, 'Confira na próxima tela. O que a DANFE não traz, você preenche lá.'];
  }
  return ['Criar nota', 'Comece pela DANFE, a folha que vem com a mercadoria.'];
}

/** O que o Ouvir lê depois da leitura. */
export const falaDaLeitura = (f: Formulario) =>
  `${chamadaDaFase('lida', f)[0]} na DANFE. ${achados(f).map(([rotulo, valor]) => `${rotulo}: ${valor}.`).join(' ')}`;

function achados(f: Formulario) {
  const { campos, remetente, destinatario } = f;
  const parte = (nome?: string, cidade?: string) => [nome, cidade].filter(Boolean).join(', ');
  const notas = f.chaves.split(/\s+/).filter(Boolean).length;
  return (
    [
      ['Quem manda', parte(remetente.nome, campos.origem_municipio)],
      ['Quem recebe', parte(destinatario.nome, campos.destino_municipio)],
      ['Produto', campos.produto ?? ''],
      ['Peso', emNumero(campos.peso) ? br.peso(emNumero(campos.peso)) : ''],
      ['Valor da mercadoria', emNumero(campos.valor_carga) ? real(emNumero(campos.valor_carga)) : ''],
      ['NF-e', notas ? `${notas} ${notas === 1 ? 'chave lida' : 'chaves lidas'}` : ''],
    ] as [string, string][]
  ).filter(([, valor]) => valor);
}

export function ComecarPelaDanfe({ f, agir, fase, setFase, continuar, podeLer, travou, aoLer }: {
  f: Formulario; agir: Agir; fase: Fase; setFase: (fase: Fase) => void; continuar: () => unknown; podeLer: () => Promise<void>; travou: boolean; aoLer: (lendo: boolean) => void;
}) {
  const semSinal = useSemSinal();
  const [erro, setErro] = useState('');
  const [jeito, setJeito] = useState<'chave' | 'sem'>(); // o outro jeito aberto embaixo da linha dele
  const [camera, setCamera] = useState(false); // lendo o código de barras
  const [codigo, setCodigo] = useState<Conferencia>(); // lido: a foto da folha só completa o resto
  const [duvida, setDuvida] = useState<Duvida>();
  const [naoSubiu, setNaoSubiu] = useState<NaoSubiu>();
  const [vista, setVista] = useState<string>(); // a foto escolhida, só na memória: sai ao trocar e ao deixar a tela
  useEffect(() => () => void (vista && URL.revokeObjectURL(vista)), [vista]);
  const largo = useLargo(); // no computador, o PDF e a chave vêm na frente; a câmera é do celular
  // O endereço buscado pelo CEP ou CNPJ entra antes do Continuar: sem esperar, a tela pedia o que o app já ia preencher.
  // Com sinal ruim a espera acaba em 8 segundos, e o que chegar depois ainda entra no campo vazio.
  const entrou = async (lida: Parameters<Formulario['preencher']>[0]) => {
    await Promise.race([f.preencher(lida), new Promise((ok) => setTimeout(ok, 8000))]);
    setFase('lida');
  };
  const ler = (leitura: Ler) =>
    agir(async () => {
      setErro('');
      f.setLeitura(''); // o aviso da leitura guardada sem sinal era da foto anterior
      try {
        // Quem vai ao cadastro e volta sem fazer não sai do podeLer: a tela fica onde estava.
        const lida = await leitura((foto) => (aoLer(true), podeLer().then(() => (setVista(foto?.corpo instanceof Blob ? URL.createObjectURL(foto.corpo) : undefined), setFase('lendo')))), codigo?.chave, (p) => f.guardarLinhas(p));
        if (!lida) return; // desistiu do seletor de arquivos
        if ('duvida' in lida) return (setDuvida(lida), setFase('duvida'));
        await entrou(lida);
      } catch (x) {
        setErro(porque(x));
        if (x instanceof NaoSubiu) setNaoSubiu(x);
        setFase(x instanceof NaoSubiu ? 'naoSubiu' : !(x instanceof SemSessao) ? 'ruim' : codigo ? 'codigo' : 'danfe');
      } finally {
        aoLer(false);
      }
    });
  // Solta ou escolhida no Início do computador: a leitura começa ao abrir.
  useEffect(() => {
    const levada = pegarDanfe();
    if (levada) void ler(levada);
  }, []);
  const foto = (daCamera = true) => void ler((aoEscolher, chave, guardar) => fotografarELer(undefined, { aoEscolher, guardar }, daCamera, chave));
  const leuCodigo = (c: Conferencia) => {
    setCamera(false);
    setJeito(undefined);
    setCodigo(c);
    setFase('codigo');
  };
  const soComCodigo = codigo ? (
    <Botao e={botoes} secundario texto="Seguir só com o código" acao={() => void agir(async () => (setFase('lendo'), entrou({ ...codigo, conferencia: codigo })))} />
  ) : null;

  if (fase === 'lendo') {
    const procura = (
      <Placa titulo="O que o app procura">
        <View role="status" aria-label="Lendo a DANFE" aria-busy style={{ gap: 14 }}>
          {PROCURA.map((nome, i) => (
            <View key={nome} style={e.entre}>
              <Text style={e.apoio}>{nome}</Text>
              <View style={[estilos.osso, { width: `${50 - (i % 3) * 8}%` }]} />
            </View>
          ))}
        </View>
        <Texto apoio>Se foi foto, ela é apagada quando você confirma a Nota ou em 24 horas.</Texto>
      </Placa>
    );
    if (!vista) return procura;
    return (
      <Duas>
        <Coluna>
          <View role="img" aria-label="A sua foto da DANFE" style={[estilos.visor, estilos.lendo, anima.chega]}>
            <Image source={{ uri: vista }} resizeMode="contain" style={estilos.foto} aria-hidden accessible={false} />
            <View style={[estilos.foto, anima.luz]} />
            {CANTOS.map((canto, i) => <View key={i} style={[estilos.canto, canto]} />)}
          </View>
        </Coluna>
        <Coluna estreita>{procura}</Coluna>
      </Duas>
    );
  }
  if (fase === 'duvida' && duvida) {
    return (
      <Placa titulo="Qual destas chaves está no papel?">
        <QualChave duvida={duvida} escolher={(como) => void ler(async (aoEscolher) => (await aoEscolher(), como()))} nenhuma={() => (setCodigo(undefined), setFase('danfe'))} />
      </Placa>
    );
  }
  if (fase === 'lida') {
    return (
      <Placa titulo="Lido da DANFE">
        <Dados linhas={achados(f)} chegam />
        {f.erros.nfes ? <Aviso tom="aviso" texto={f.erros.nfes} /> : null}
        {f.leitura ? <Aviso tom="info" texto={f.leitura} /> : null}
        <NaoLidos f={f} agir={agir} />
        <AbrirOutraNota f={f} />
        <Botao e={botoes} texto="Continuar" acao={continuar} />
        {semSinal || travou ? <Botao e={botoes} secundario texto="Preencher à mão" acao={() => setFase('formulario')} /> : null}
      </Placa>
    );
  }
  if (semSinal) {
    return (
      <Placa titulo="Sem sinal, preencha à mão">
        {fase === 'ruim' ? <Aviso tom="info" texto={erro} /> : null}
        <Texto>{leitorNoAparelho ? 'Conferir a chave só dá com sinal, mas o celular lê a foto da DANFE sem sinal: os campos aparecem quando o sinal voltar.' : 'Ler a DANFE e conferir a chave só dá com sinal.'} O que você preencher fica guardado neste aparelho e sobe quando o sinal voltar.</Texto>
        {leitorNoAparelho ? <Botao e={botoes} icone="camera" texto="Tirar foto da DANFE" acao={() => foto()} /> : null}
        <Botao e={botoes} icone="file-pen" secundario={leitorNoAparelho} texto="Preencher à mão" acao={() => (codigo && f.preencher({ ...codigo, conferencia: codigo }), setFase('formulario'))} />
      </Placa>
    );
  }
  const tentarDeNovo = fase === 'naoSubiu' && naoSubiu ? (
    <Botao e={botoes} texto="Tentar de novo" acao={() => void ler(async (aoEscolher) => (await aoEscolher(naoSubiu.foto), naoSubiu.deNovo()))} />
  ) : null;

  return (
    <Duas>
      <Coluna>
        {largo ? (
          <>
            {tentarDeNovo}
            {fase === 'ruim' ? <Aviso texto={f.leitura || erro} /> : null}
            <SoltarDanfe aoLevar={(leitura) => void ler(leitura)} />
            {soComCodigo}
          </>
        ) : <Placa>
          {fase === 'ruim' ? (
            <>
              <Aviso texto={f.leitura || erro} />
              <Text role="heading" aria-level={2} style={e.tituloPlaca}>Para sair boa</Text>
              <Lembretes itens={['Folha aberta, em cima do banco ou do capô', 'As quatro pontas dentro do quadro', 'Sem a sombra da sua mão']} />
            </>
          ) : (
            <View style={estilos.visor} role="img" aria-label="Folha da DANFE de exemplo dentro do quadro da câmera">
              <Image source={require('../../assets/danfe.webp')} style={estilos.folha} resizeMode="cover" aria-hidden accessible={false} />
              {CANTOS.map((canto, i) => <View key={i} style={[estilos.canto, canto]} />)}
            </View>
          )}
          {tentarDeNovo}
          <Botao e={botoes} secundario={!!tentarDeNovo} icone="camera" texto={codigo ? 'Tirar foto da folha inteira' : fase === 'ruim' || tentarDeNovo ? 'Tirar outra foto' : 'Tirar foto da DANFE'} acao={() => foto()} />
          {soComCodigo}
          <Texto apoio>Deixe a folha inteira no quadro. A foto é apagada quando você confirma a Nota ou em 24 horas.</Texto>
        </Placa>}
      </Coluna>
      <Coluna estreita>
        <Placa titulo="Outros jeitos de mandar">
          <Lista>
            {largo ? null : <LinhaLink icone="upload" titulo="Enviar o arquivo da nota (XML ou PDF)" sub="O arquivo que mandaram para você" acao={() => void ler((aoEscolher, chave) => escolherELerArquivo(undefined, aoEscolher, chave))} />}
            {largo ? (
              <LinhaLink icone="camera" titulo="Enviar uma foto da DANFE" sub="Apagada quando você confirma a Nota ou em 24 horas" acao={() => foto(false)} />
            ) : <LinhaLink icone="image" titulo="Escolher uma foto" sub="Uma que já está no celular" acao={() => foto(false)} />}
            {codigo ? null : (
              <View style={{ gap: 14 }}>
                <LinhaLink icone="scan-line" titulo={camera ? 'Fechar a câmera' : 'Ler código de barras da DANFE'} acao={() => setCamera(!camera)} />
                {camera ? <LeitorDaDanfe estilo={e.texto} aoLer={leuCodigo} /> : null}
              </View>
            )}
            {largo || codigo ? null : <View style={{ gap: 14 }}>
              <LinhaLink icone="pencil" titulo="Digitar os 44 números" sub="A chave de acesso, de 4 em 4" acao={() => setJeito(jeito === 'chave' ? undefined : 'chave')} />
              {jeito === 'chave' ? <DigitarChave aoLer={leuCodigo} /> : null}
            </View>}
            <View style={{ gap: 14 }}>
              <LinhaLink icone="package" titulo="A carga não tem NF-e" sub="Como numa mudança" acao={() => setJeito(jeito === 'sem' ? undefined : 'sem')} />
              {jeito === 'sem' ? (
                <View>
                  <Texto>Descreva a carga. O app faz a declaração que acompanha o CT-e.</Texto>
                  <Campo e={botoes} rotulo="O que você vai levar" valor={f.campos.declaracao} mudar={(declaracao) => f.setCampos((c) => ({ ...c, declaracao }))} />
                  <Campo e={botoes} rotulo="Peso aproximado, em kg" formato="numero" valor={f.campos.peso} mudar={(peso) => f.setCampos((c) => ({ ...c, peso }))} />
                  <Botao e={botoes} secundario texto="Seguir com a Nota" acao={continuar} />
                </View>
              ) : null}
            </View>
            <LinhaLink icone="file-pen" titulo="Preencher à mão" sub="Sem a DANFE na mão" acao={() => setFase('formulario')} />
          </Lista>
        </Placa>
      </Coluna>
    </Duas>
  );
}

/** A chave digitada, de 4 em 4, conferida no aparelho e no servidor como a do código de barras. */
function DigitarChave({ aoLer }: { aoLer: (c: Conferencia) => void }) {
  const [chave, setChave] = useState('');
  const [erro, setErro] = useState('');
  const so = chave.toUpperCase().replace(/[^0-9A-Z]/g, '').slice(0, 44);
  const conferir = async () => {
    const c = conferirNoAparelho(so);
    if (c.erro) return setErro(c.erro);
    try {
      const lida = await conferirChave(so);
      if (lida.erro) setErro(lida.erro);
      else aoLer(lida);
    } catch (x) {
      setErro(porque(x));
    }
  };
  return (
    <View>
      <Campo e={botoes} rotulo="Chave de acesso da NF-e" ajuda="Fica embaixo do código de barras. O app separa de 4 em 4." formato="chave" valor={so} mudar={(v) => (setChave(v), setErro(''))} erro={erro} linhas />
      <Texto apoio>{`${so.length} de 44`}</Texto>
      <Botao e={botoes} secundario texto="Conferir a chave" acao={conferir} ocupado={so.length < 44} />
    </View>
  );
}

const B = 3; // a grossura das marcas de canto
const CANTOS = [
  { top: 16, left: 16, borderTopWidth: B, borderLeftWidth: B, borderTopLeftRadius: 12 },
  { top: 16, right: 16, borderTopWidth: B, borderRightWidth: B, borderTopRightRadius: 12 },
  { bottom: 16, left: 16, borderBottomWidth: B, borderLeftWidth: B, borderBottomLeftRadius: 12 },
  { bottom: 16, right: 16, borderBottomWidth: B, borderRightWidth: B, borderBottomRightRadius: 12 },
];
const estilos = StyleSheet.create({
  visor: { width: '100%', aspectRatio: 1 / 1.05, borderRadius: raio.placa, overflow: 'hidden', backgroundColor: '#171B18' },
  folha: { position: 'absolute', top: 0, left: 0, width: '100%', height: '100%', transform: [{ rotate: '-2.4deg' }, { scale: 1.08 }] },
  lendo: { maxWidth: 460 },
  foto: { position: 'absolute', top: 0, left: 0, width: '100%', height: '100%' },
  canto: { position: 'absolute', width: 34, height: 34, borderColor: '#FFFFFF' },
  osso: { height: 20, borderRadius: 8, backgroundColor: cor.placa2 },
});
