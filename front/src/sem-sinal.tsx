// O aviso dos rascunhos sem sinal (#68), em toda tela: enquanto há rascunho no aparelho, diz que o documento ainda
// não existe; com o sinal de volta (ou a cada tela nova, depois do login) sobe sozinho e pede para conferir.
import { Link, usePathname } from 'expo-router';
import { useEffect, useState } from 'react';
import { cor } from './tema';
import { StyleSheet, Text, View } from 'react-native';

import { subir, type Subida } from './rascunho';
import { listar } from './rascunho-guardado';
import { useSemSinal, useVez } from './sinal';

export const SEM_SINAL = 'Sem sinal: o rascunho está guardado neste aparelho e sobe quando o sinal voltar. O documento ainda não existe e a carga não pode sair sem ele.';
const ABERTO = 'Este rascunho ainda não é documento e a carga não pode sair com ele. Toque em Conferir para ele subir.';

export function RascunhosSemSinal() {
  const tela = usePathname();
  const vez = useVez();
  const semSinal = useSemSinal();
  const [aberto, setAberto] = useState(false);
  const [pendentes, setPendentes] = useState(0);
  const [prontas, setProntas] = useState<string[]>([]);
  const [erro, setErro] = useState<string>();

  useEffect(() => {
    let relogio: ReturnType<typeof setTimeout> | undefined;
    let espera = 5_000;
    let saiu = false;
    const sincronizar = async () => {
      const { subidas, erro: recusa, aberto: naTela, semRede } = await subir().catch((): Subida => ({ subidas: [] }));
      const faltam = (await listar().catch(() => [])).length;
      // Duas buscas podem esperar a mesma subida: cada Nota aparece uma vez.
      setProntas((atuais) => [...new Set([...atuais, ...subidas.map((n) => n.name)])]);
      setPendentes(faltam);
      setErro(recusa);
      setAberto(Boolean(naTela));
      // Na estrada o primeiro pedido depois que o sinal volta costuma falhar, e o navegador não avisa de novo.
      if (!semRede || saiu) return;
      clearTimeout(relogio);
      relogio = setTimeout(sincronizar, espera);
      espera = Math.min(espera * 2, 60_000);
    };
    sincronizar();
    globalThis.addEventListener?.('online', sincronizar);
    return () => {
      saiu = true;
      clearTimeout(relogio);
      globalThis.removeEventListener?.('online', sincronizar);
    };
  }, [tela, vez]);

  return (
    <View>
      {pendentes ? (
        <Text accessibilityRole="alert" style={styles.aviso}>
          {erro ?? (aberto && !semSinal ? ABERTO : SEM_SINAL)}
        </Text>
      ) : null}
      {prontas.map((nome) => (
        <Link key={nome} href={{ pathname: '/nota', params: { nome } }} style={styles.pronta}>
          Sua nota está pronta, confira e toque em Emitir.
        </Link>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  aviso: { backgroundColor: cor.aviso, color: cor.sobreAcao, fontWeight: '700', padding: 8, textAlign: 'center' },
  pronta: { backgroundColor: cor.acao, color: cor.sobreAcao, fontWeight: '700', padding: 8, textAlign: 'center' },
});
