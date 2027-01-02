// Ditar em vez de digitar, com o reconhecimento de voz do próprio navegador (Web Speech API). O app não grava nem guarda o áudio.
import { stop as calarOuvir } from 'expo-speech';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { Icone } from './icone';
import { Aviso, Texto } from './pecas';
import { alvo, cor, raio } from './tema';

type Motor = {
  lang: string;
  processLocally?: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onstart: (() => void) | null;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
};
type Classe = { new (): Motor; available?: (o: { langs: string[]; processLocally: boolean }) => Promise<string> };
const doNavegador = () => {
  const g = globalThis as { SpeechRecognition?: Classe; webkitSpeechRecognition?: Classe };
  return g.SpeechRecognition ?? g.webkitSpeechRecognition;
};

const NADA = 'Não ouvimos nada. Toque no microfone e diga o que aconteceu.';
const ERROS: Record<string, string> = {
  'no-speech': NADA,
  'not-allowed': 'O microfone está bloqueado. Libere o microfone para este site no navegador, ou toque no microfone do teclado.',
  'audio-capture': 'Não achamos o microfone deste aparelho. Você pode escrever.',
};

/** O microfone dentro da caixa de texto (`children`), no canto de baixo. `aoOuvir` recebe cada frase pronta. `parado`: o texto está sendo enviado, e a voz não pode mais mudar o campo. */
export function Falar({ aoOuvir, parado, temTexto, children }: { aoOuvir: (fala: string) => void; parado?: boolean; temTexto?: boolean; children?: ReactNode }) {
  const [semRecurso, setSemRecurso] = useState(() => !doNavegador());
  const [estado, setEstado] = useState<'' | 'abrindo' | 'ouvindo'>('');
  const [erro, setErro] = useState('');
  const motor = useRef<Motor | null>(null);

  const largar = () => {
    const m = motor.current;
    motor.current = null;
    if (m) m.onstart = m.onresult = m.onerror = m.onend = null;
    m?.abort();
    setEstado('');
  };
  useEffect(() => largar, []);
  useEffect(() => {
    if (parado) largar();
  }, [parado]);

  const falar = async () => {
    setErro('');
    setEstado('abrindo');
    void Promise.resolve(calarOuvir()).catch(() => undefined); // o Ouvir do app não pode entrar no ditado
    let comecou = false, ouviu = false, avisou = false;
    try {
      // shortcut: uma frase por toque (sem `continuous`); deixar contínuo depois de provar em celulares Android de verdade.
      const Voz = doNavegador()!;
      const m = (motor.current = new Voz());
      m.lang = 'pt-BR';
      // Só no toque, e não ao abrir a tela: esta pergunta derruba a página no Chromium sem o serviço de voz (headless-shell 161).
      const noAparelho = await Voz.available?.({ langs: ['pt-BR'], processLocally: true }).catch(() => '');
      if (motor.current !== m) return; // parou, enviou ou saiu da tela enquanto o navegador respondia
      if (noAparelho === 'available') m.processLocally = true; // com o português já instalado, a voz não sai do aparelho
      m.onstart = () => ((comecou = true), setEstado('ouvindo'));
      m.onresult = ({ results }) => {
        const fala = Array.from(results, (r) => r[0].transcript.trim()).join(' ').trim();
        if (fala) (ouviu = true), aoOuvir(fala);
      };
      m.onerror = ({ error }) => {
        avisou = true;
        if (error === 'aborted') return;
        if (ERROS[error]) setErro(ERROS[error]);
        else if (error === 'network' && globalThis.navigator?.onLine === false) setErro('Sem internet para ouvir você. Você pode escrever.');
        else setSemRecurso(true);
      };
      m.onend = () => {
        motor.current = null;
        setEstado('');
        if (!comecou && !avisou) setSemRecurso(true); // o navegador tem o nome do recurso, mas ele não abre
        else if (!ouviu && !avisou) setErro(NADA);
      };
      m.start();
    } catch {
      largar();
      setSemRecurso(true);
    }
  };
  // stop() ainda entrega o que já foi dito; antes de o microfone abrir, não há o que entregar.
  const parar = () => (estado === 'ouvindo' ? motor.current?.stop() : largar());

  return (
    <View style={{ gap: 8 }}>
      <View>
        {children}
        {semRecurso ? null : (
          <Pressable
            role="button"
            aria-label={estado ? 'Parar' : 'Falar'}
            aria-disabled={parado}
            disabled={parado}
            onPress={estado ? parar : () => void falar()}
            style={[estilos.botao, estado ? estilos.ouvindo : temTexto && estilos.fraco, temTexto && estilos.semFundo]}
          >
            <Icone nome={estado ? 'square' : 'mic'} cor={!estado ? cor.acao : temTexto ? cor.erro : cor.sobreErro} />
          </Pressable>
        )}
      </View>
      <View aria-live="polite">{estado ? <Texto>{estado === 'ouvindo' ? 'Ouvindo. Pode falar.' : 'Abrindo o microfone.'}</Texto> : null}</View>
      <Texto apoio>{semRecurso ? 'Para falar, toque no microfone do teclado.' : 'Ao falar, a sua voz pode passar pelo serviço do celular ou do navegador.'}</Texto>
      <Aviso texto={erro} />
    </View>
  );
}

const estilos = StyleSheet.create({
  botao: { position: 'absolute', right: 8, bottom: 8, width: alvo.minimo, height: alvo.minimo, borderRadius: raio.redondo, alignItems: 'center', justifyContent: 'center', backgroundColor: cor.acaoFundo },
  ouvindo: { backgroundColor: cor.erro },
  fraco: { opacity: 0.45 },
  semFundo: { backgroundColor: 'transparent' }, // o que está escrito aparece por trás
});
