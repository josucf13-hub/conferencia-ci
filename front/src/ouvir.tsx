// O Ouvir de cada placa (docs/telas.md): lê em voz alta, com a voz do aparelho, sem mandar o texto para fora.
import { speak, stop } from 'expo-speech';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';

import { porExtenso } from './fala';
import { Icone } from './icone';
import { cor, letra, raio } from './tema';

/** "R$ 4.500,00" se fala "quatro mil e quinhentos reais", sem "e zero centavos". */
export const semZeroCentavos = (texto: string) => texto.replace(/(R\$\s?[\d.]+),00(?!\d)/g, '$1');

/** `nome`: de que placa é, quando há várias na tela. `viva`: sobre a cor da marca, com a borda que o separa do fundo. */
export function Ouvir({ texto, nome, viva }: { texto: string; nome?: string; viva?: boolean }) {
  const [falando, setFalando] = useState(false);
  useEffect(() => () => void stop(), [texto]); // sair da placa, ou ela mudar, cala a voz
  const falar = async () => {
    await stop(); // sem isto a fala nova espera a antiga acabar
    if (falando) return setFalando(false);
    const fim = () => setFalando(false);
    setFalando(true);
    speak(porExtenso(semZeroCentavos(texto)), { language: 'pt-BR', onDone: fim, onStopped: fim, onError: fim });
  };
  return (
    <Pressable role="button" aria-label={nome ? `Ouvir: ${nome}` : 'Ouvir esta placa'} aria-pressed={falando} onPress={falar} style={[estilo.botao, viva && estilo.sobreMarca, falando && estilo.falando]}>
      <Icone nome="ouvir" tamanho={28} cor={falando ? cor.sobreAcao : cor.acao} />
      <Text style={[estilo.texto, falando && { color: cor.sobreAcao }]}>Ouvir</Text>
    </Pressable>
  );
}

export const ALTURA_DO_OUVIR = 76;
const estilo = StyleSheet.create({
  botao: { minWidth: 76, minHeight: ALTURA_DO_OUVIR, borderRadius: raio.placa, backgroundColor: cor.acaoFundo, alignItems: 'center', justifyContent: 'center', gap: 2, paddingHorizontal: 8 },
  sobreMarca: { borderWidth: 2, borderColor: cor.sobreMarca },
  falando: { backgroundColor: cor.acao },
  texto: { fontFamily: letra.texto, fontSize: 15, fontWeight: '700', color: cor.acao },
});
