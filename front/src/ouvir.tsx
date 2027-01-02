// O Ouvir de cada placa (docs/telas.md): lê em voz alta, com a voz do aparelho, sem mandar o texto para fora.
import { speak, stop } from 'expo-speech';
import { useEffect, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { porExtenso } from './fala';
import { Icone } from './icone';
import { cor, letra, raio, tamanho } from './tema';

/** "R$ 4.500,00" se fala "quatro mil e quinhentos reais", sem "e zero centavos". */
export const semZeroCentavos = (texto: string) => texto.replace(/(R\$\s?[\d.]+),00(?!\d)/g, '$1');

// No iPhone, o botão do silencioso cala também a voz do app, e a página não tem como saber se ele está ligado.
const noIphone = () => Platform.OS === 'ios' || /iPhone/.test(globalThis.navigator?.userAgent ?? '');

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
    <View>
      <Pressable role="button" aria-label={nome ? `Ouvir: ${nome}` : 'Ouvir esta placa'} aria-pressed={falando} onPress={falar} style={[estilo.botao, viva && estilo.sobreMarca, falando && estilo.falando]}>
        <Icone nome="ouvir" tamanho={28} cor={falando ? cor.sobreAcao : cor.acao} />
        <Text style={[estilo.texto, falando && { color: cor.sobreAcao }]}>Ouvir</Text>
      </Pressable>
      {falando && noIphone() ? <Text style={estilo.dica}>Sem som? Tire o celular do silencioso.</Text> : null}
    </View>
  );
}

export const ALTURA_DO_OUVIR = 76;
const estilo = StyleSheet.create({
  botao: { minWidth: 76, minHeight: ALTURA_DO_OUVIR, borderRadius: raio.placa, backgroundColor: cor.acaoFundo, alignItems: 'center', justifyContent: 'center', gap: 2, paddingHorizontal: 8 },
  sobreMarca: { borderWidth: 2, borderColor: cor.sobreMarca },
  // Por cima da margem da placa, sem ocupar lugar: nada na tela se mexe.
  dica: { position: 'absolute', right: 0, bottom: '100%', marginBottom: 4, width: Platform.OS === 'web' ? ('max-content' as never) : 300, pointerEvents: 'none', borderRadius: raio.campo, borderWidth: 1, borderColor: cor.controle, backgroundColor: cor.placa, color: cor.tinta, paddingHorizontal: 10, paddingVertical: 3, fontFamily: letra.texto, fontSize: tamanho.rotulo, lineHeight: 18 },
  falando: { backgroundColor: cor.acao },
  texto: { fontFamily: letra.texto, fontSize: 15, fontWeight: '700', color: cor.acao },
});
