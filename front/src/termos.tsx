// Os Termos de uso: os links das páginas públicas (rota/web.py) e o aceite, que cobre a conta nova, a antiga e a versão nova.
// O que falta aceitar vem no index.html, como a marca, e é conferido de novo depois de entrar.
import { useState, useSyncExternalStore } from 'react';
import { Linking, Pressable, Text } from 'react-native';

import { chamar } from './api';
import { Botao, estilos } from './componentes';
import { porque } from './mensagem';
import { Aviso, botoes, Coluna, data, e, Marcar, Placa, Tela, Texto, Titulo } from './pecas';
import { sairDoAparelho } from './sair';
import { ORIGEM } from './servidor';
import { alvo, cor } from './tema';

type Falta = { versao: string; ja_aceitou: boolean; vale_desde: string | null };
type Pagina = { rota?: { termos?: Falta | null } };
const API = 'rota.nucleo.doctype.texto_legal.texto_legal';
const ouvintes = new Set<() => void>();
const atual = () => (globalThis as Pagina).rota?.termos ?? null;

function mudar(termos: Falta | null) {
  (globalThis as Pagina).rota = { ...(globalThis as Pagina).rota, termos };
  ouvintes.forEach((avisar) => avisar());
}

export const useTermos = () => useSyncExternalStore((avisar) => (ouvintes.add(avisar), () => ouvintes.delete(avisar)), atual, () => null);
export const aceitar = (versao: string) => chamar(`${API}.aceitar`, { versao }).then(() => mudar(null));

/** Depois de entrar. `leu`: marcou a caixa no cadastro, e o aceite já é gravado. Sem resposta, o servidor confere ao fazer a Nota. */
export const conferirTermos = (leu: boolean) =>
  chamar(`${API}.pendente`).then(({ falta }) => (falta && leu ? aceitar(falta.versao).catch(() => mudar(falta)) : mudar(falta)), () => undefined);

type Endereco = 'termos' | 'privacidade' | 'certificado-a1' | 'excluir-conta';
export const abrirTexto = (endereco: Endereco) => () => Linking.openURL(`${ORIGEM}/${endereco}`);

export function LinkLegal({ endereco, texto, centro }: { endereco: Endereco; texto: string; centro?: boolean }) {
  return (
    <Pressable role="link" onPress={abrirTexto(endereco)} style={{ minHeight: alvo.minimo, justifyContent: 'center' }}>
      <Text style={[e.texto, { color: cor.acao, textDecorationLine: 'underline' }, centro && { textAlign: 'center' }]}>{texto}</Text>
    </Pressable>
  );
}

/** A caixa do aceite e, separada, a ciência da política. `centro`: na tela Criar conta, que é toda centralizada. */
export function CaixaDosTermos({ marcado, mudar: marcar, centro, erro }: { marcado: boolean; mudar: (v: boolean) => void; centro?: boolean; erro?: string }) {
  return (
    <>
      <LinkLegal endereco="termos" texto="Ler os Termos de uso" centro={centro} />
      <Marcar texto="Li e aceito os Termos de uso" marcado={marcado} mudar={marcar} />
      {erro ? <Text role="alert" style={[estilos.erro, centro && { textAlign: 'center' }]}>{erro}</Text> : null}
      <LinkLegal endereco="privacidade" texto="Como usamos os seus dados: Política de privacidade" centro={centro} />
    </>
  );
}

/** Ao lado de Enviar certificado (seção 10 do termo). O servidor grava a versão e o hash do texto. */
export const ACEITE_DO_A1 = 'Marque que você leu e aceita o termo do certificado.';
export function CaixaDoCertificado({ marcado, mudar: marcar }: { marcado: boolean; mudar: (v: boolean) => void }) {
  return (
    <>
      <LinkLegal endereco="certificado-a1" texto="Ler o Termo de guarda e uso do certificado A1" />
      <Marcar
        texto="Li o Termo de guarda e uso do certificado A1. Autorizo o Nota Fácil Caminhoneiro a guardar a chave do meu certificado, cifrada, e a usar essa chave só para os usos listados na seção 4 deste termo."
        marcado={marcado}
        mudar={marcar}
      />
    </>
  );
}

/** No site de teste, o que quem envia um certificado de verdade lê e aceita antes (certificado.meu_certificado, `teste`). */
export function AceiteDoTeste({ texto, marcado, mudar: marcar }: { texto?: string | null; marcado: boolean; mudar: (v: boolean) => void }) {
  if (!texto) return null;
  return (
    <>
      <Aviso tom="info" texto={texto} />
      <Marcar texto="Li e aceito enviar meu certificado para o teste" marcado={marcado} mudar={marcar} />
    </>
  );
}

/** Cobre o app até a pessoa aceitar. Quem já aceitou a versão anterior pode deixar para depois: precisa encerrar, cancelar e baixar. */
export function AceiteDosTermos({ falta }: { falta: Falta }) {
  const [marcado, setMarcado] = useState(false);
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const agir = (acao: () => Promise<unknown>) => {
    setErro('');
    setOcupado(true);
    acao().catch((x) => setErro(porque(x))).finally(() => setOcupado(false));
  };
  const continuar = () => (marcado ? agir(() => aceitar(falta.versao)) : setErro('Marque que você leu e aceita os Termos de uso.'));
  return (
    <Tela estreita>
      <Coluna>
        <Titulo>{falta.ja_aceitou ? 'Os Termos de uso mudaram' : 'Termos de uso'}</Titulo>
        <Placa>
          <Texto>
            {falta.ja_aceitou
              ? `Leia a versão nova. ${falta.vale_desde ? `Ela vale a partir de ${data(falta.vale_desde)}. ` : ''}Depois disso, só faz Nota nova quem aceitou. Encerrar, cancelar e baixar continuam liberados.`
              : 'Este é o contrato entre você e a empresa que cuida do app. Leia antes de começar.'}
          </Texto>
          <CaixaDosTermos marcado={marcado} mudar={setMarcado} />
          {erro ? <Aviso tom="erro" texto={erro} /> : null}
          <Botao e={botoes} texto="Aceitar e continuar" acao={continuar} ocupado={ocupado} />
          {falta.ja_aceitou
            ? <Botao e={botoes} secundario texto="Agora não" acao={() => mudar(null)} />
            : <Botao e={botoes} secundario icone="log-out" texto="Sair" acao={() => agir(sairDoAparelho)} />}
        </Placa>
      </Coluna>
    </Tela>
  );
}
