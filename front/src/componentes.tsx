// Componentes de formulário de todas as telas. Cada tela passa a sua folha de estilos em `e`; sem ela, valem as
// medidas da tela Documentos (`estilos`). As chaves lidas: campo, rotulo (ou texto), entrada, opcao, marcada, texto
// (ou rotulo, no texto da opção), botao, textoBotao, ocupado, botaoSecundario e textoSecundario.
import { useCallback, useLayoutEffect, useReducer, useRef, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View, type TextInputProps } from 'react-native';

import { erroDoDocumento, limpar, mostrar, type Formato } from './formatos';
import { Icone } from './icone';
import type { NomeIcone } from './icones';
import { alvo, cor, espaco, letra, move, raio, tamanho } from './tema';
import { porque } from './mensagem';

type Estilos = Record<string, any>;
/** Os botões de pecas.tsx, que têm o par da placa na cor da marca. Sem eles, `viva` sai sem fundo nem letra. */
type ComViva = Estilos & { botaoViva: object; textoViva: object };

const olho = { position: 'absolute', right: 6, top: 0, bottom: 0, width: 48, alignItems: 'center', justifyContent: 'center' } as const;

const NUMEROS = { keyboardType: 'number-pad' } as const;
const COM_VIRGULA = { keyboardType: 'decimal-pad' } as const;
const COM_LETRAS = { autoCapitalize: 'characters', autoCorrect: false } as const; // o CNPJ e a placa têm letras: teclado inteiro
const TECLADO: Record<Formato, TextInputProps> = {
  cpf: NUMEROS, cnpj: COM_LETRAS, documento: COM_LETRAS, placa: COM_LETRAS, celular: { keyboardType: 'phone-pad' }, cep: NUMEROS, chave: NUMEROS, chaves: NUMEROS,
  data: NUMEROS, data_hora: NUMEROS, dinheiro: COM_VIRGULA, numero: COM_VIRGULA, percentual: COM_VIRGULA,
};

export function Campo(
  props: { rotulo: string; valor?: string | null; mudar: (v: string) => void; formato?: Formato; secreto?: boolean; linhas?: boolean; erro?: string; ajuda?: string; e?: Estilos } & Omit<
    TextInputProps,
    'value' | 'onChangeText'
  >,
) {
  const { rotulo, valor, mudar, formato, secreto, linhas, ajuda, e = estilos as Estilos, ...resto } = props;
  const [foco, setFoco] = useState(false);
  const [aberto, setAberto] = useState(false); // o olho mostra o que foi digitado
  const travado = resto.editable === false;
  const [saiu, setSaiu] = useState(false);
  const [editando, setEditando] = useState(false); // o texto só muda com a tecla: mudar ao tocar soltaria a seleção da pessoa
  const erro = props.erro || (saiu && !foco ? erroDoDocumento(formato, valor) : '');
  // O navegador joga o cursor para o fim quando a máscara muda o texto: guarda onde ele estava e devolve depois de desenhar.
  const edicao = useRef<{ caixa: HTMLInputElement; cursor: number; adiante: boolean }>(undefined);
  const [, redesenhar] = useReducer((n: number) => n + 1, 0); // a tecla recusada também volta o texto e o cursor
  useLayoutEffect(() => {
    const { caixa, cursor } = edicao.current ?? {};
    edicao.current = undefined;
    if (caixa && globalThis.document?.activeElement === caixa) caixa.setSelectionRange(cursor!, cursor!);
  });
  const digitado = (texto: string) => {
    if (!formato) return mudar(texto);
    const novo = limpar(formato, texto, valor, { ...edicao.current, editando });
    if (edicao.current) edicao.current.cursor = novo.cursor;
    redesenhar();
    setEditando(true);
    mudar(novo.cru);
  };
  return (
    <View style={e.campo}>
      <Text style={e.rotulo ?? e.texto}>{rotulo}</Text>
      {ajuda ? <Text style={[estilos.ajuda, { marginBottom: 8 }]}>{ajuda}</Text> : null}
      <View>
        <TextInput
          aria-label={rotulo}
          accessibilityHint={ajuda}
          value={formato ? mostrar(formato, valor, editando) : (valor ?? '')}
          onChange={(ev) => {
            const { target: caixa, nativeEvent } = ev as unknown as { target?: HTMLInputElement; nativeEvent?: { inputType?: string } };
            if (formato && typeof caixa?.selectionStart === 'number') edicao.current = { caixa, cursor: caixa.selectionStart, adiante: nativeEvent?.inputType === 'deleteContentForward' };
          }}
          onChangeText={digitado}
          autoCapitalize="none"
          {...(formato ? TECLADO[formato] : null)}
          secureTextEntry={secreto && !aberto}
          multiline={linhas}
          placeholderTextColor={cor.tinta2}
          style={[e.entrada, foco && { borderColor: cor.acao }, travado && { backgroundColor: cor.placa2, borderColor: cor.linha, color: cor.tinta2 }, linhas && { minHeight: 96 }, secreto && { paddingRight: 60 }, erro ? { borderColor: cor.erro } : null]}
          {...(erro ? { 'aria-invalid': true } : null)}
          {...resto}
          onFocus={(ev) => {
            setFoco(true);
            resto.onFocus?.(ev);
          }}
          onBlur={(ev) => {
            setFoco(false);
            setSaiu(true);
            setEditando(false);
            resto.onBlur?.(ev);
          }}
        />
        {secreto ? (
          <Pressable role="button" aria-label={aberto ? 'Esconder o que digitei' : 'Mostrar o que digitei'} onPress={() => setAberto(!aberto)} style={olho}>
            <Icone nome={aberto ? 'eye-off' : 'eye'} tamanho={24} cor={cor.tinta} />
          </Pressable>
        ) : null}
      </View>
      {erro ? (
        <Text role="alert" style={[estilos.erro, { marginTop: 6, marginBottom: 0 }]}>
          {erro}
        </Text>
      ) : null}
    </View>
  );
}

/** Seis números, um por casa: o PIN e o código do e-mail. É um campo só por cima das casas, para colar, apagar e ler em voz alta. */
export function SeisNumeros({ rotulo, ajuda, valor, mudar, secreto, codigo }: { rotulo: string; ajuda?: string; valor: string; mudar: (v: string) => void; secreto?: boolean; codigo?: boolean }) {
  const [foco, setFoco] = useState(false);
  const [aberto, setAberto] = useState(false);
  const vez = Math.min(valor.length, 5);
  return (
    <View style={estilos.campo}>
      <View style={[seis.topo, !secreto && !ajuda && { marginBottom: 6 }]}>
        <Text style={[estilos.rotulo, seis.rotulo]}>{rotulo}</Text>
        {secreto ? (
          <Pressable role="button" aria-label={aberto ? 'Esconder o PIN' : 'Mostrar o PIN'} onPress={() => setAberto(!aberto)} style={seis.olho}>
            <Icone nome={aberto ? 'eye-off' : 'eye'} tamanho={24} cor={cor.tinta} />
          </Pressable>
        ) : null}
      </View>
      {ajuda ? <Text style={[estilos.ajuda, { marginBottom: 8 }]}>{ajuda}</Text> : null}
      <View>
        <View style={seis.casas} aria-hidden>
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <View key={i} style={[seis.casa, foco && i === vez && { borderColor: cor.acao, borderWidth: 3 }]}>
              <Text style={seis.numero}>{valor[i] ? (secreto && !aberto ? '•' : valor[i]) : ''}</Text>
            </View>
          ))}
        </View>
        <TextInput
          aria-label={rotulo}
          accessibilityHint={ajuda}
          value={valor}
          onChangeText={(v) => mudar(v.replace(/\D/g, '').slice(0, 6))}
          secureTextEntry={secreto && !aberto}
          keyboardType="number-pad"
          autoComplete={codigo ? 'one-time-code' : 'off'}
          autoFocus={codigo}
          caretHidden
          onFocus={() => setFoco(true)}
          onBlur={() => setFoco(false)}
          style={seis.campo}
        />
      </View>
    </View>
  );
}

const seis = StyleSheet.create({
  topo: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  rotulo: { flex: 1, minWidth: 0, marginBottom: 0 },
  olho: { width: alvo.minimo, height: alvo.minimo, alignItems: 'center', justifyContent: 'center' },
  casas: { flexDirection: 'row', gap: 8, maxWidth: 380 },
  casa: { flex: 1, minWidth: 0, height: 60, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, backgroundColor: cor.placa, alignItems: 'center', justifyContent: 'center' },
  numero: { fontFamily: letra.texto, fontSize: 26, lineHeight: 32, fontWeight: '700', color: cor.tinta },
  campo: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, opacity: 0, fontSize: tamanho.texto },
});

export function Escolha(props: { rotulo: string; opcoes: Record<string, string>; valor?: string; mudar: (v: string) => void; e?: Estilos }) {
  const e: Estilos = props.e ?? estilos;
  return (
    <View role="radiogroup" aria-label={props.rotulo} style={e.campo}>
      <Text style={e.rotulo}>{props.rotulo}</Text>
      {Object.entries(props.opcoes).map(([codigo, nome]) => (
        <Opcao key={codigo} e={e} texto={nome} marcada={props.valor === codigo} aoEscolher={() => props.mudar(codigo)} />
      ))}
    </View>
  );
}

export function Opcao(props: { texto: string; marcada: boolean; aoEscolher: () => void; children?: ReactNode; e?: Estilos }) {
  const e: Estilos = props.e ?? estilos;
  return (
    <Pressable role="radio" aria-label={props.texto} aria-checked={props.marcada} onPress={props.aoEscolher} style={[e.opcao, props.marcada && e.marcada]}>
      <View style={radio.linha}>
        <View style={[radio.circulo, props.marcada && radio.circuloMarcado]}>{props.marcada ? <View style={radio.miolo} /> : null}</View>
        <View style={radio.conteudo}>
          <Text style={e.texto ?? [e.rotulo, { marginBottom: 0 }]}>{props.texto}</Text>
          {props.children}
        </View>
      </View>
    </Pressable>
  );
}

export function Resumo(props: { rotulo: string; valor?: string | null; e?: Estilos }) {
  const e: Estilos = props.e ?? estilos;
  return (
    <Text style={e.texto}>
      <Text style={{ fontWeight: '700' }}>{`${props.rotulo}: `}</Text>
      {props.valor ?? ''}
    </Text>
  );
}

/** `viva`: o principal da placa na cor da marca; o tipo exige os botões de pecas.tsx. */
/** `perigo`: o do socorro, vermelho cheio (idem). `nome`: o do botão para quem ouve a tela, quando o texto se repete ou é mais curto. */
export function Botao(
  props: { texto: string; acao: () => void; ocupado?: boolean; secundario?: boolean; perigo?: boolean; nome?: string; icone?: NomeIcone } & ({ viva: true; e: ComViva } | { viva?: false; e?: Estilos }),
) {
  const daPeca: Estilos = props.e ?? estilos;
  const e: Estilos = props.viva ? { ...daPeca, botao: daPeca.botaoViva, textoBotao: daPeca.textoViva } : props.perigo ? { ...daPeca, botao: daPeca.botaoPerigo, textoBotao: daPeca.textoPerigo } : daPeca;
  return (
    <Pressable
      role="button"
      aria-label={props.nome ?? props.texto}
      aria-disabled={props.ocupado}
      disabled={props.ocupado}
      onPress={props.acao}
      style={({ pressed }) => [move.aperto, props.secundario ? e.botaoSecundario : e.botao, props.icone && { flexDirection: 'row', gap: 10 }, pressed && { transform: [{ scale: 0.97 }] }, !props.secundario && props.ocupado && e.ocupado]}
    >
      {props.icone ? <Icone nome={props.icone} tamanho={22} cor={props.ocupado && !props.secundario ? cor.tinta2 : props.secundario ? cor.tinta : props.viva ? cor.sobreAcento : props.perigo ? cor.sobreErro : cor.sobreAcao} /> : null}
      <Text style={[props.secundario ? e.textoSecundario : e.textoBotao, !props.secundario && props.ocupado && e.textoOcupado, props.icone && { flexShrink: 1 }]}>{props.texto.replace(/-e\b/g, '-\u2060e')}</Text>
    </Pressable>
  );
}

/** Uma ação por vez, com o erro do servidor na tela. `calado`: a leitura da volta para a tela, que não trava os botões; o erro ou o acerto de uma leitura velha não mexe no da nova. */
export function useAcao() {
  const [erro, setErro] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const vez = useRef(0);
  const agir = useCallback(async (acao: () => Promise<unknown>) => {
    vez.current++;
    setErro('');
    setOcupado(true);
    try {
      await acao();
    } catch (e) {
      setErro(porque(e));
    } finally {
      setOcupado(false);
    }
  }, []);
  const calado = useCallback(async (ler: () => Promise<unknown>) => {
    const esta = ++vez.current;
    const motivo = await ler().then(() => '', porque);
    if (esta === vez.current) setErro(motivo);
  }, []);
  return { erro, ocupado, agir, calado };
}

export const Erro = ({ texto }: { texto: string }) =>
  texto ? (
    <Text role="alert" style={estilos.erro}>
      {texto}
    </Text>
  ) : null;

/** Os reboques do conjunto: até 3. */
export function Marcar({ opcoes, marcados, mudar, limite = 3 }: { opcoes: Record<string, string>; marcados: string[]; mudar: (v: string[]) => void; limite?: number }) {
  return Object.entries(opcoes).map(([codigo, nome]) => {
    const marcado = marcados.includes(codigo);
    return (
      <Pressable key={codigo} role="checkbox" aria-checked={marcado} aria-label={nome} style={[estilos.opcao, marcado && estilos.marcada]}
        onPress={() => mudar(marcado ? marcados.filter((m) => m !== codigo) : [...marcados, codigo].slice(0, limite))}>
        <View style={[radio.linha, { alignItems: 'center' }]}>
          <View style={[radio.circulo, radio.caixa, marcado && radio.circuloMarcado]}>{marcado ? <Icone nome="check" tamanho={18} cor={cor.sobreAcao} /> : null}</View>
          <Text style={[estilos.rotulo, radio.conteudo, { marginBottom: 0 }]}>{nome}</Text>
        </View>
      </Pressable>
    );
  });
}
// A bolinha da opção: o mesmo sinal do protótipo, além da borda e do fundo da marcada.
const radio = StyleSheet.create({
  linha: { flexDirection: 'row', alignItems: 'flex-start', gap: 14 },
  circulo: { width: 26, height: 26, marginTop: 1, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.tinta2, alignItems: 'center', justifyContent: 'center' },
  caixa: { borderRadius: 8 },
  circuloMarcado: { borderColor: cor.acao, backgroundColor: cor.acao },
  miolo: { width: 10, height: 10, borderRadius: raio.redondo, backgroundColor: cor.sobreAcao },
  conteudo: { flex: 1, minWidth: 0 },
});

export const estilos = StyleSheet.create({
  tela: { alignItems: 'center', padding: espaco.tela, backgroundColor: cor.fundo },
  titulo: { marginBottom: 16, fontFamily: letra.titulo, fontSize: tamanho.tituloTela, fontWeight: letra.pesoTitulo, lineHeight: 32, color: cor.tinta },
  secao: { marginTop: 24, marginBottom: 8, fontFamily: letra.titulo, fontSize: tamanho.titulo, fontWeight: letra.pesoTitulo, color: cor.tinta },
  campo: { width: '100%', marginBottom: 12 },
  rotulo: { fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700', color: cor.tinta, marginBottom: 6 },
  entrada: {
    minHeight: alvo.botao, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, paddingVertical: 12, paddingHorizontal: 16,
    backgroundColor: cor.placa, color: cor.tinta, fontFamily: letra.texto, fontSize: tamanho.texto,
  },
  achados: { marginBottom: 12 },
  ajuda: { fontFamily: letra.texto, fontSize: tamanho.apoio, color: cor.tinta2, marginBottom: 12 },
  erro: { fontFamily: letra.texto, fontSize: tamanho.apoio, fontWeight: '700', color: cor.erro, marginBottom: 12 },
  opcao: { width: '100%', minHeight: alvo.minimo, borderWidth: 2, borderColor: cor.controle, borderRadius: raio.campo, padding: 16, marginBottom: 8 },
  marcada: { borderColor: cor.acao, borderWidth: 3, backgroundColor: cor.acaoFundo },
  linha: { width: '100%', marginBottom: 8, fontFamily: letra.texto, fontSize: tamanho.texto, color: cor.tinta },
  botao: {
    width: '100%', minHeight: alvo.botao, justifyContent: 'center', backgroundColor: cor.acao, borderRadius: raio.botao,
    paddingVertical: 10, paddingHorizontal: 24, alignItems: 'center', marginTop: 8, marginBottom: 12,
  },
  textoBotao: { color: cor.sobreAcao, fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700' },
  botaoSecundario: {
    width: '100%', minHeight: alvo.botao, justifyContent: 'center', borderRadius: raio.botao, borderWidth: 2, borderColor: cor.controle,
    paddingVertical: 10, paddingHorizontal: 24, alignItems: 'center', marginTop: 8, marginBottom: 12,
  },
  textoSecundario: { color: cor.tinta, fontFamily: letra.texto, fontSize: tamanho.texto, fontWeight: '700' },
  ocupado: { backgroundColor: cor.placa2, borderWidth: 2, borderColor: cor.linha },
  textoOcupado: { color: cor.tinta2 },
  link: { alignSelf: 'flex-start', minHeight: alvo.minimo, paddingVertical: 12, fontFamily: letra.texto, fontSize: tamanho.apoio, fontWeight: '700', color: cor.acao, textDecorationLine: 'underline' },
});

// O Resumo lê `texto`: a folha padrão não tem, e o texto ficava centrado.
export const esquerda = { texto: estilos.linha };
