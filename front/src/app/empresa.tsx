// Empresa (#87): o índice. Cada parte abre a própria tela em ?ver= (../empresa). API em rota/nucleo/empresa.py.
import * as DocumentPicker from 'expo-document-picker';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { chavePublica } from '../aparelho';
import { Botao, Campo, estilos } from '../componentes';
import { Convites } from '../convites';
import { Caminhoes } from '../empresa/caminhoes';
import { API, para, Parte, Recados, useAgir, useMinha, type Minha } from '../empresa/comum';
import { DadosDaEmpresa } from '../empresa/dados';
import { Aparelhos, Equipe } from '../empresa/equipe';
import { Motoristas } from '../empresa/motoristas';
import * as br from '../formatos';
import type { NomeIcone } from '../icones';
import { LiberacaoDoCNPJ } from '../liberacao';
import { lerProntidao, type Falta, type Prontidao } from '../para-emitir';
import { Aviso, BotaoLink, documento, LinhaLink, LinkTexto, Lista, Placa, Selo, Tela, Texto, Titulo, useLargo } from '../pecas';
import { CampoPin, type MeuAparelho } from '../pin';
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
          ] : null}
        </Lista>
      </Placa>
      <LinkTexto href="/preparadas" texto="Notas preparadas para TAC" />
    </Tela>
  );
}

function Cadastrar({ minha }: { minha: Minha }) {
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
    // shortcut: o base64 do seletor só existe na web, como em Documentos.
    const arquivo = (await DocumentPicker.getDocumentAsync({ base64: true })).assets?.[0];
    if (arquivo?.base64) setPfx({ nome: arquivo.name, base64: arquivo.base64.split(',').pop() as string });
  }
  // O A1 prova quem é a Empresa: o CNPJ e a razão social vêm dele, e este aparelho passa a ser o que emite.
  const cadastrar = () =>
    agir(async () => {
      if (!termo) throw new Error(ACEITE_DO_A1);
      const chave_aparelho = await chavePublica(true);
      await chamar('rota.nucleo.certificado.enviar', { pfx_secret: pfx?.base64, password: senha, chave_aparelho, pin_secret: pin || undefined, aceite_do_termo: 1, ...(teste ? { aceite_do_teste: aceite ? 1 : 0 } : {}) });
      await chamar(`${API}criar`, {});
    }, 'Empresa cadastrada. Confira o regime, a inscrição estadual e o endereço.');

  return (
    <Tela estreita>
      <Titulo>Empresa</Titulo>
      <Convites convites={minha.convites} aoAceitar={(c) => (c.papel === 'Motorista' ? router.replace('/inicio') : agir(async () => undefined, 'Você entrou na equipe.'))} />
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

export default function Empresa() {
  const { ver, qual } = useLocalSearchParams<{ ver?: string; qual?: string }>();
  const { minha, erro } = useMinha();
  if (!minha)
    return (
      <Tela estreita>
        <Titulo>Empresa</Titulo>
        {erro ? <Aviso texto={erro} /> : <Text role="status" style={estilos.ajuda}>Carregando a Empresa...</Text>}
      </Tela>
    );
  if (!minha.empresa) return <Cadastrar minha={minha} />;

  const gestor = minha.eu?.papel === 'Gestor';
  if (ver === 'motoristas') return <Motoristas minha={minha} gestor={gestor} qual={qual} />;
  if (ver === 'caminhoes') return <Caminhoes minha={minha} gestor={gestor} qual={qual} />;
  // O resto é só do Gestor; para quem não é, o endereço abre o índice.
  if (gestor && ver === 'equipe') return <Equipe minha={minha} qual={qual} />;
  if (gestor && ver === 'aparelhos') return <Aparelhos minha={minha} qual={qual} />;
  if (gestor && ver === 'certificado') return <Certificado minha={minha} />;
  if (gestor && ver === 'dados') return <DadosDaEmpresa minha={minha} />;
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
