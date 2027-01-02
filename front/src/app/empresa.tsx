// Empresa (#87): o índice. Cada parte abre a própria tela em ?ver= (../empresa). API em rota/nucleo/empresa.py.
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { escolherArquivo } from '../arquivo';
import { Bloco, Chegou, Osso, OssoCampos, OssoLinhas, OssoTitulo, TelaCarregando } from '../carregando';
import { Botao, Campo, Escolha, estilos } from '../componentes';
import { Convites } from '../convites';
import { Caminhoes } from '../empresa/caminhoes';
import { para, Parte, Recados, useAgir, useMinha, type Minha } from '../empresa/comum';
import { DadosDaEmpresa } from '../empresa/dados';
import { Aparelhos, Equipe } from '../empresa/equipe';
import { Motoristas } from '../empresa/motoristas';
import * as br from '../formatos';
import type { NomeIcone } from '../icones';
import { LiberacaoDoCNPJ } from '../liberacao';
import { papelDaTela } from '../papel';
import { lerProntidao, type Falta, type Prontidao } from '../para-emitir';
import { Aviso, BotaoLink, Coluna, documento, Duas, LinhaLink, LinkTexto, Lista, Placa, Selo, Tela, Texto, Titulo, useLargo, Voltar } from '../pecas';
import { CampoPin, type MeuAparelho } from '../pin';
import { EnviarECPF, ProdutorRural } from '../produtor';
import { SuspensaoDoEmitente } from '../suspensao';
import { ACEITE_DO_A1, AceiteDoTeste, CaixaDoCertificado } from '../termos';
import { estado } from '../ufs';

const conta = (n: number, um: string, muitos: string) => `${br.numero(n)} ${n === 1 ? um : muitos}`;
const resumoDosMotoristas = (lista: NonNullable<Minha['motoristas']>) => {
  const usam = lista.filter((m) => m.acesso === 'Ativo').length;
  if (!lista.length) return 'Nenhum ainda';
  return `${br.numero(lista.length)}, ${usam ? conta(usam, 'usa', 'usam') : 'nenhum usa'} o app`;
};
const resumoDaFrota = (lista: NonNullable<Minha['veiculos']>) => {
  const reboques = lista.filter((v) => v.tipo === 'Reboque').length;
  const partes = [lista.length - reboques ? conta(lista.length - reboques, 'caminhão', 'caminhões') : '', reboques ? conta(reboques, 'reboque', 'reboques') : ''];
  return partes.filter(Boolean).join(' e ') || 'Nenhum ainda';
};

// No celular, o nome da Empresa ocupa menos, para as sete linhas caberem na tela.
const menor = [estilos.titulo, { marginBottom: 0, fontSize: 20, lineHeight: 26 }];

function Indice({ minha, gestor }: { minha: Minha; gestor: boolean }) {
  const [posso, setPosso] = useState<Prontidao>();
  useFocusEffect(useCallback(() => void lerProntidao().then(setPosso, () => undefined), [])); // ao voltar de uma parte, o que faltava pode não faltar mais
  const { agir } = useAgir('indice');
  const largo = useLargo();
  const empresa = minha.empresa!;
  const falta = (...quais: Falta[]) => quais.some((q) => posso?.falta?.includes(q));
  const linha = (icone: NomeIcone, titulo: string, sub: string, ver: string, emFalta = false) => (
    <LinhaLink key={ver} push icone={icone} titulo={titulo} sub={sub} href={para(ver)} tom={emFalta ? 'aviso' : undefined} selo={emFalta ? <Selo texto="Falta" tom="aviso" icone="triangle-alert" /> : undefined} />
  );
  const uf = posso?.liberacao?.uf;
  return (
    <Tela estreita>
      <View style={{ gap: 4 }}>
        {largo ? <Titulo>{empresa.razao_social}</Titulo> : <Text role="heading" aria-level={1} style={menor}>{empresa.razao_social}</Text>}
        <Texto apoio>{`CNPJ ${documento(String(empresa.cnpj))}. Você é ${minha.eu?.papel}${minha.eu?.pode_emitir ? ' e pode emitir' : ''}.`}</Texto>
      </View>
      <Recados em="indice" />
      <SuspensaoDoEmitente />
      <Convites convites={minha.convites} aoAceitar={() => agir(async () => undefined, 'Você entrou na equipe.')} />
      <Placa>
        <Lista justa>
          {linha('id-card', 'Motoristas', resumoDosMotoristas(minha.motoristas ?? []), 'motoristas')}
          {linha('truck', 'Caminhões', resumoDaFrota(minha.veiculos ?? []), 'caminhoes', falta('caminhao'))}
          {gestor ? [
            linha('users', 'Equipe do escritório', conta(minha.equipe?.length ?? 0, 'pessoa', 'pessoas'), 'equipe'),
            linha('smartphone', 'Aparelhos', minha.aparelhos?.length ? conta(minha.aparelhos.length, 'emite', 'emitem') : 'Nenhum ainda', 'aparelhos'),
            linha('key-round', 'Certificado A1', minha.certificado_validade ? `Vale até ${br.data(minha.certificado_validade)}` : 'Nenhum ativo', 'certificado', falta('certificado')),
            linha('building-2', 'Dados da Empresa', 'Endereço, RNTRC e seguro', 'dados', falta('emitente', 'rntrc')),
            linha('map-pin', 'Liberação no estado', posso?.liberacao?.liberado && uf ? `${estado(uf)} liberou` : 'Testar o CNPJ', 'estado', falta('estado')),
            <LinhaLink key="contador" push icone="files" titulo="Contador da Empresa" sub="Convidar e ver quem tem acesso" href="/contadores" />,
          ] : null}
        </Lista>
      </Placa>
      <LinkTexto href="/preparadas" texto="Notas preparadas para TAC" />
      {papelDaTela() ? <LinkTexto href="/empresa?ver=outra" texto="Cadastrar outra Empresa" /> : null}
    </Tela>
  );
}

/** Quem ainda não tem Empresa: ela nasce sozinha do certificado do CNPJ (rota/nucleo/empresa.py, decidir). Com vários papéis (#122), o
 * certificado dela entra por aqui, e `outra` é a segunda. */
function Cadastrar({ minha, outra }: { minha: Minha; outra?: boolean }) {
  const [comCpf, setComCpf] = useState('');
  const [pfx, setPfx] = useState<{ nome: string; base64: string }>();
  const [senha, setSenha] = useState('');
  const [termo, setTermo] = useState(false);
  const [teste, setTeste] = useState<string | null>(); // o aviso do site de teste
  const [aceite, setAceite] = useState(false);
  const [pin, setPin] = useState('');
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const { agir, erro, agindo } = useAgir('indice');
  useEffect(() => {
    chamar('rota.nucleo.aparelho.meu_aparelho').then(setAparelho, () => undefined);
    chamar('rota.nucleo.certificado.meu_certificado').then((c) => setTeste(c.teste), () => undefined);
  }, []);

  async function escolherPfx() {
    const arquivo = await escolherArquivo();
    if (arquivo) setPfx({ nome: arquivo.nome, base64: arquivo.base64.split(',').pop() as string });
  }
  // O A1 prova quem é a Empresa: o CNPJ e a razão social vêm dele, e este aparelho passa a ser o que emite.
  const cadastrar = () =>
    agir(async () => {
      if (!termo) throw new Error(ACEITE_DO_A1);
      const chave_aparelho = await chavePublica(true);
      await chamar('rota.nucleo.certificado.enviar', { empresa_nova: 1, pfx_secret: pfx?.base64, password: senha, chave_aparelho, pin_secret: pin || undefined, aceite_do_termo: 1, ...(teste ? { aceite_do_teste: aceite ? 1 : 0 } : {}) });
    }, 'Empresa cadastrada. Confira o regime, a inscrição estadual e o endereço.').then((certo) => certo && outra && router.replace('/empresa'));

  return (
    <Tela estreita>
      {outra ? <Voltar href="/empresa" texto="Empresa" /> : null}
      <Titulo>{outra ? 'Cadastrar outra Empresa' : 'Empresa'}</Titulo>
      <Convites convites={minha.convites} aoAceitar={(c) => (c.papel === 'Motorista' ? router.replace('/inicio') : agir(async () => undefined, 'Você entrou na equipe.'))} />
      {minha.produtor_rural && !outra ? <Escolha rotulo="Quem contrata" opcoes={{ '': 'Empresa com CNPJ', cpf: 'Produtor rural com CPF' }} valor={comCpf} mudar={setComCpf} /> : null}
      {minha.produtor_rural && !outra && comCpf ? (
        <Placa titulo="Entrar como produtor rural">
          <Texto>Envie o seu e-CPF A1. Ele prova quem você é: o CPF e o nome vêm dele. Você contrata Frete, sem equipe, frota nem emissão no app.</Texto>
          <EnviarECPF texto="Entrar como produtor rural" pronto={() => void agir(async () => undefined)} />
        </Placa>
      ) : !papelDaTela() ? (
        <Placa titulo="Cadastrar a Empresa">
          <Texto>Envie o certificado A1 da Empresa. Ele precisa estar no seu CPF, como responsável.</Texto>
          <BotaoLink href="/documentos" icone="upload" texto="Enviar o certificado" />
        </Placa>
      ) : (
        <Placa titulo="Cadastrar a Empresa">
          <Texto>Envie o certificado A1 da Empresa. Ele precisa estar no seu CPF, como responsável.</Texto>
          <Botao icone={pfx ? 'file-check' : 'upload'} texto={pfx ? `Arquivo: ${pfx.nome}` : 'Escolher arquivo .pfx'} acao={escolherPfx} secundario />
          <Campo rotulo="Senha do certificado" valor={senha} mudar={setSenha} secreto />
          <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
          <AceiteDoTeste texto={teste} marcado={aceite} mudar={setAceite} />
          <CaixaDoCertificado marcado={termo} mudar={setTermo} />
          <Aviso texto={erro} />
          <Botao texto="Cadastrar Empresa" ocupado={agindo} acao={cadastrar} />
        </Placa>
      )}
    </Tela>
  );
}

const Certificado = ({ minha }: { minha: Minha }) => (
  <Parte titulo="Certificado A1">
    <Placa>
      <Texto>{minha.certificado_validade ? `Vale até ${br.data(minha.certificado_validade)}.` : 'Nenhum certificado ativo.'}</Texto>
      <Texto apoio>O novo precisa estar no CPF de quem envia, como responsável pelo CNPJ.</Texto>
      <BotaoLink push href="/documentos?ver=certificado" icone="upload" texto="Enviar certificado novo" />
    </Placa>
  </Parte>
);

const LISTAS: Record<string, string> = { motoristas: 'Motoristas', caminhoes: 'Caminhões', equipe: 'Equipe do escritório', aparelhos: 'Aparelhos' };
const PARTES: Record<string, string> = { certificado: 'Certificado A1', dados: 'Dados da Empresa', estado: 'Liberação no estado' };

/** Cada parte espera no formato dela. */
function EmpresaCarregando({ ver = '', qual }: { ver?: string; qual?: string }) {
  const largo = useLargo();
  const lista = LISTAS[ver];
  if (!lista && !PARTES[ver])
    return (
      <TelaCarregando estreita oque="Buscando a sua Empresa">
        <View style={{ gap: 4 }}>
          {largo ? <View><OssoTitulo /><OssoTitulo /></View> : <View><Osso l="86%" id="titulo-carregando" /><Osso l="52%" /></View>}
          <Osso l="92%" a={largo ? 26 : 52} />
        </View>
        <Placa><OssoLinhas n={7} icone justa /></Placa>
      </TelaCarregando>
    );
  if (!lista)
    return (
      <TelaCarregando estreita oque="Buscando a sua Empresa" topo={<><Voltar href="/empresa" texto="Empresa" /><Titulo>{PARTES[ver]}</Titulo></>}>
        <Placa>{ver === 'dados' ? <OssoCampos n={5} /> : <><Osso l="46%" /><Osso l="90%" a={52} /><Bloco /></>}</Placa>
      </TelaCarregando>
    );
  // No celular, a ficha de um abre sozinha; no computador, ao lado da lista.
  if (qual && !largo)
    return (
      <TelaCarregando estreita oque="Buscando a sua Empresa" topo={<Voltar href={para(ver)} texto={lista} />}>
        <OssoTitulo />
        <Placa><OssoCampos n={3} /><Bloco /></Placa>
      </TelaCarregando>
    );
  const linhas = <>{ver === 'aparelhos' ? null : <Bloco />}<Placa><OssoLinhas n={3} selo={ver === 'motoristas'} /></Placa></>;
  return (
    <TelaCarregando estreita={!largo} oque="Buscando a sua Empresa" topo={<><Voltar href="/empresa" texto="Empresa" /><Titulo>{lista}</Titulo></>}>
      {largo ? <Duas><Coluna estreita>{linhas}</Coluna><Coluna><Placa><Osso l="90%" /><Osso l="60%" /></Placa></Coluna></Duas> : linhas}
    </TelaCarregando>
  );
}

export default function Empresa() {
  const { ver, qual, entidade } = useLocalSearchParams<{ ver?: string; qual?: string; entidade?: string }>();
  const { minha, erro } = useMinha();
  if (!minha && !erro) return <EmpresaCarregando ver={ver ?? (entidade && 'dados')} qual={qual} />;
  if (!minha)
    return (
      <Tela estreita>
        <Titulo>Empresa</Titulo>
        <Aviso texto={erro} />
      </Tela>
    );
  return <Chegou><DaEmpresa minha={minha} ver={ver} qual={qual} entidade={entidade} /></Chegou>;
}

function DaEmpresa({ minha, ver, qual, entidade }: { minha: Minha; ver?: string; qual?: string; entidade?: string }) {
  if (!minha.empresa) return <Cadastrar minha={minha} />;
  if (ver === 'outra' && papelDaTela()) return <Cadastrar minha={minha} outra />;
  if (minha.empresa.cpf) return <ProdutorRural nome={String(minha.empresa.razao_social)} cpf={String(minha.empresa.cpf)} aviso={minha.aviso} />;

  const gestor = minha.eu?.papel === 'Gestor';
  if (ver === 'motoristas') return <Motoristas minha={minha} gestor={gestor} qual={qual} />;
  if (ver === 'caminhoes') return <Caminhoes minha={minha} gestor={gestor} qual={qual} />;
  // O resto é só do Gestor; para quem não é, o endereço abre o índice.
  if (gestor && ver === 'equipe') return <Equipe minha={minha} qual={qual} />;
  if (gestor && ver === 'aparelhos') return <Aparelhos minha={minha} qual={qual} />;
  if (gestor && ver === 'certificado') return <Certificado minha={minha} />;
  // O link da Entidade abre direto nos dados, onde se escolhe quem trouxe a Empresa.
  if (gestor && (ver === 'dados' || (entidade && !ver))) return <DadosDaEmpresa minha={minha} convite={entidade} />;
  if (gestor && ver === 'estado')
    return (
      <Parte titulo="Liberação no estado">
        <Placa titulo="Teste do CNPJ no seu estado">
          <LiberacaoDoCNPJ pedirUf semTitulo />
        </Placa>
      </Parte>
    );
  return <Indice minha={minha} gestor={gestor} />;
}
