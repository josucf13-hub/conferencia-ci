// O começo da Nota nova (o protótipo aprovado): a foto da DANFE no centro, os outros jeitos embaixo e, depois da
// leitura, o que o app achou. O formulário só abre depois disso, ou quando a pessoa escolhe preencher à mão.
import { useEffect, useState } from 'react';
import { Image, StyleSheet, Text, View } from 'react-native';

import { Botao, Campo } from '../componentes';
import { conferirChave, conferirNoAparelho, escolherELerPdf, fotografarELer, pegarDanfe, type Conferencia, type Ler } from '../danfe';
import { emNumero } from '../dinheiro';
import { Aviso, botoes, Coluna, Dados, Duas, e, Lembretes, LinhaLink, Lista, Placa, real, Texto, useLargo } from '../pecas';
import { useSemSinal } from '../sinal';
import { LeitorDaDanfe } from '../leitor';
import { leitorNoAparelho } from '../leitor-danfe';
import { SoltarDanfe } from '../soltar-danfe';
import { cor, raio } from '../tema';
import type { Agir } from './comum';
import type { Formulario } from './formulario';
import { NaoLidos } from './nao-lidos';
import { porque } from '../mensagem';
import * as br from '../formatos';

export type Fase = 'danfe' | 'lendo' | 'ruim' | 'lida' | 'formulario';
const PROCURA = ['Quem manda', 'Quem recebe', 'Produto', 'Peso', 'Valor da mercadoria', 'NF-e'];

/** O título da tela em cada fase. */
export function chamadaDaFase(fase: Fase, f: Formulario): [string, string?] {
  if (fase === 'lendo') return ['Lendo a DANFE', 'Você vai conferir tudo antes de emitir.'];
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

export function ComecarPelaDanfe({ f, agir, fase, setFase, continuar }: { f: Formulario; agir: Agir; fase: Fase; setFase: (fase: Fase) => void; continuar: () => void }) {
  const semSinal = useSemSinal();
  const [erro, setErro] = useState('');
  const [jeito, setJeito] = useState<'chave' | 'sem'>(); // o outro jeito aberto embaixo da linha dele
  const largo = useLargo(); // no computador, o PDF e a chave vêm na frente; a câmera é do celular
  const ler = (leitura: Ler) =>
    agir(async () => {
      setErro('');
      f.setLeitura(''); // o aviso da leitura guardada sem sinal era da foto anterior
      try {
        const lida = await leitura(() => setFase('lendo'), (p) => f.guardarLinhas(p));
        if (!lida) return; // desistiu do seletor de arquivos
        f.preencher(lida);
        setFase('lida');
      } catch (x) {
        setErro(porque(x));
        setFase('ruim');
      }
    });
  // Solta ou escolhida no Início do computador: a leitura começa ao abrir.
  useEffect(() => {
    const levada = pegarDanfe();
    if (levada) void ler(levada);
  }, []);
  const foto = (camera = true) => void ler((aoEscolher, guardar) => fotografarELer(undefined, { aoEscolher, guardar }, camera));

  if (fase === 'lendo') {
    return (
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
  }
  if (fase === 'lida') {
    return (
      <Placa titulo="Lido da DANFE">
        <Dados linhas={achados(f)} />
        {f.leitura ? <Aviso tom="info" texto={f.leitura} /> : null}
        <NaoLidos f={f} agir={agir} />
        <Botao e={botoes} texto="Continuar" acao={continuar} />
      </Placa>
    );
  }
  if (semSinal) {
    return (
      <Placa titulo="Sem sinal, preencha à mão">
        {fase === 'ruim' ? <Aviso tom="info" texto={erro} /> : null}
        <Texto>{leitorNoAparelho ? 'Conferir a chave só dá com sinal, mas o celular lê a foto da DANFE sem sinal: os campos aparecem quando o sinal voltar.' : 'Ler a DANFE e conferir a chave só dá com sinal.'} O que você preencher fica guardado neste aparelho e sobe quando o sinal voltar.</Texto>
        {leitorNoAparelho ? <Botao e={botoes} icone="camera" texto="Tirar foto da DANFE" acao={() => foto()} /> : null}
        <Botao e={botoes} icone="file-pen" secundario={leitorNoAparelho} texto="Preencher à mão" acao={() => setFase('formulario')} />
      </Placa>
    );
  }
  return (
    <Duas>
      <Coluna>
        {largo ? (
          <>
            {fase === 'ruim' ? <Aviso texto={f.leitura || erro} /> : null}
            <SoltarDanfe aoLevar={(leitura) => void ler(leitura)} />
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
          <Botao e={botoes} icone="camera" texto={fase === 'ruim' ? 'Tirar outra foto' : 'Tirar foto da DANFE'} acao={() => foto()} />
          <Texto apoio>Deixe a folha inteira no quadro. A foto é apagada quando você confirma a Nota ou em 24 horas.</Texto>
        </Placa>}
      </Coluna>
      <Coluna estreita>
        <Placa titulo="Outros jeitos de mandar">
          <Lista>
            {largo ? (
              <LinhaLink icone="camera" titulo="Enviar uma foto da DANFE" sub="Apagada quando você confirma a Nota ou em 24 horas" acao={() => foto(false)} />
            ) : <LinhaLink icone="image" titulo="Escolher uma foto" sub="Uma que já está no celular" acao={() => foto(false)} />}
            {largo ? null : <LinhaLink icone="upload" titulo="Enviar o PDF da DANFE" sub="O arquivo que mandaram para você" acao={() => ler((aoEscolher) => escolherELerPdf(undefined, aoEscolher))} />}
            <View style={{ gap: 14 }}>
              <LinhaLink icone="scan-line" titulo={f.camera ? 'Fechar a câmera' : 'Ler o código de barras da DANFE'} acao={() => f.setCamera(!f.camera)} />
              {f.camera ? (
                <LeitorDaDanfe estilo={e.texto} aoLer={(c) => (f.preencher({ ...c, conferencia: c }), setFase('lida'))} />
              ) : null}
            </View>
            {largo ? null : <View style={{ gap: 14 }}>
              <LinhaLink icone="pencil" titulo="Digitar os 44 números" sub="A chave de acesso, de 4 em 4" acao={() => setJeito(jeito === 'chave' ? undefined : 'chave')} />
              {jeito === 'chave' ? <DigitarChave aoLer={(c) => (f.preencher({ ...c, conferencia: c }), setFase('lida'))} /> : null}
            </View>}
            <View style={{ gap: 14 }}>
              <LinhaLink icone="package" titulo="A carga não tem NF-e" sub="Como numa mudança" acao={() => setJeito(jeito === 'sem' ? undefined : 'sem')} />
              {jeito === 'sem' ? (
                <View>
                  <Texto>Descreva a carga. O app faz a declaração que acompanha o CT-e.</Texto>
                  <Campo e={botoes} rotulo="O que você vai levar" valor={f.campos.declaracao} mudar={(declaracao) => f.setCampos((c) => ({ ...c, declaracao }))} />
                  <Campo e={botoes} rotulo="Peso aproximado, em kg" formato="numero" valor={f.campos.peso} mudar={(peso) => f.setCampos((c) => ({ ...c, peso }))} />
                  <Botao e={botoes} secundario texto="Seguir com a Nota" acao={() => setFase('formulario')} />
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
  canto: { position: 'absolute', width: 34, height: 34, borderColor: '#FFFFFF' },
  osso: { height: 20, borderRadius: 8, backgroundColor: cor.placa2 },
});
