import * as DocumentPicker from 'expo-document-picker';
import { useEffect, useState } from 'react';
import { Linking, Pressable, StyleSheet, Text } from 'react-native';

import { chamar } from './api';
import { chavePublica } from './aparelho';
import { AparelhoNovo, CampoPin, MeuAparelho } from './pin';
import { Botao, estilos as comuns } from './componentes';
import { Placa } from './pecas';
import { alvo, cor, letra, tamanho } from './tema';
import { porque } from './mensagem';

// Formato de rota.nucleo.vinculo_paa.meu_vinculo (rota/nucleo/test_vinculo_paa.py).
type MeuVinculo = { aberto: boolean; situacao: string; mensagem: null | string; serie?: number };
const PES = 'https://dfe-portal.svrs.rs.gov.br/Pes';

// Vínculo do autônomo com o PAA da CNTA (#62): o arquivo de chaves do PES vai daqui e a situação volta.
export function VinculoPAA({ aoEnviar }: { aoEnviar?: () => void }) {
  const [meu, setMeu] = useState<MeuVinculo>();
  const [esteAparelho, setEsteAparelho] = useState(true);
  const [arquivo, setArquivo] = useState<{ nome: string; base64: string }>();
  const [erro, setErro] = useState('');
  const [aparelho, setAparelho] = useState<MeuAparelho>();
  const [pin, setPin] = useState('');

  async function aplicar(novo: MeuVinculo) {
    setMeu(novo);
    await verAparelho(await chamar('rota.nucleo.aparelho.meu_aparelho'));
  }
  async function verAparelho(meu: MeuAparelho) {
    setAparelho(meu);
    setEsteAparelho(!!meu.chave_publica && meu.chave_publica === (await chavePublica()));
  }

  useEffect(() => {
    // Sem resposta (caminho da CNTA fechado, conta sem CPF): a tela segue sem este bloco.
    chamar('rota.nucleo.vinculo_paa.meu_vinculo').then(aplicar, () => undefined);
  }, []);

  async function escolher() {
    // shortcut: o base64 do seletor só existe na web (o app sai por build:web); no nativo, ler com expo-file-system.
    const escolha = await DocumentPicker.getDocumentAsync({ base64: true });
    const a = escolha.assets?.[0];
    if (a?.base64) setArquivo({ nome: a.name, base64: a.base64.split(',').pop() as string });
  }
  async function enviar() {
    setErro('');
    try {
      // O arquivo vai só no corpo do POST; o nome em inglês faz o Frappe mascarar o valor no traceback.
      // Este aparelho passa a ser o que emite: vai só a chave pública do par guardado no navegador (#63).
      const pin_secret = pin || undefined;
      const novo = await chamar('rota.nucleo.vinculo_paa.enviar', { arquivo_secret: arquivo?.base64, chave_aparelho: await chavePublica(true), pin_secret });
      setArquivo(undefined);
      setPin('');
      await aplicar(novo);
      aoEnviar?.(); // o envio cria o Emitente do CPF, e a tela Documentos passa a pedir o endereço
    } catch (e) {
      setErro(porque(e));
    }
  }

  if (!meu?.aberto) return null;
  const ativo = meu.situacao === 'Ativo';
  return (
    <Placa titulo="Vínculo com a CNTA">
      <Text style={estilos.texto}>
        {meu.situacao === 'Chaves enviadas' ? 'Conferindo com a SVRS. Avisamos por e-mail quando o vínculo ficar ativo.' : ativo ? `Vínculo ativo, série ${meu.serie}.` : `Situação: ${meu.situacao}.`}
      </Text>
      {!!meu.mensagem && meu.situacao !== 'Chaves enviadas' && <Text style={estilos.texto}>{meu.mensagem}</Text>}
      {ativo && !esteAparelho && (
        <>
          <Text style={comuns.erro}>Este aparelho só lê.</Text>
          <AparelhoNovo meu={aparelho} aoMudar={verAparelho} />
        </>
      )}
      {(!ativo || !esteAparelho) && meu.situacao !== 'Suspenso' && (
        <>
          <Pressable role="link" aria-label="Abrir o PES" style={estilos.alvoLink} onPress={() => Linking.openURL(PES)}>
            <Text style={comuns.link}>Abrir o PES para fazer o vínculo e baixar o arquivo de chaves</Text>
          </Pressable>
          <Botao texto={arquivo ? `Arquivo: ${arquivo.nome}` : 'Escolher o arquivo de chaves'} acao={escolher} secundario />
          <CampoPin valor={pin} mudar={setPin} meu={aparelho} />
          <Botao texto="Enviar arquivo de chaves" acao={enviar} />
        </>
      )}
      {!!erro && (
        <Text role="alert" style={comuns.erro}>
          {erro}
        </Text>
      )}
    </Placa>
  );
}

// Mesmas medidas da tela Documentos: o texto é o do corpo da placa.
const estilos = StyleSheet.create({
  texto: { fontFamily: letra.texto, fontSize: tamanho.texto, lineHeight: 26, color: cor.tinta },
  alvoLink: { minHeight: alvo.minimo, justifyContent: 'center' },
});
