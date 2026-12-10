import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";

import { Chip, colors, DeviceMark, KeyboardStandIn, PinMark } from "./src/components";
import {
  chipLabel,
  clearExpired,
  Copy,
  formatWhen,
  orderCopies,
  PinTimes,
  receiveCopy,
  rowOf,
  sampleCopies,
  setPinned,
} from "./src/copies";
import { createLaptopLink, LaptopLink } from "./src/laptopLink";

const isWeb = Platform.OS === "web";

export default function App({ link: linkOverride }: { link?: LaptopLink | null } = {}) {
  const [now, setNow] = useState(() => new Date());
  const [copies, setCopies] = useState<Copy[]>(() => sampleCopies(new Date()));
  const [message, setMessage] = useState("");
  const [settings, setSettings] = useState({ address: "", code: "" });
  const [connecting, setConnecting] = useState(false);
  const pinTimes = useRef<PinTimes>({});

  const link = useMemo(
    () => (linkOverride !== undefined ? linkOverride : createLaptopLink(Platform.OS, settings)),
    [linkOverride, settings],
  );

  // The clock moves on; copies older than 8 hours clear unless pinned.
  useEffect(() => {
    const t = setInterval(() => {
      const d = new Date();
      setNow(d);
      setCopies((cs) => clearExpired(cs, d));
    }, 30000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (!link) return;
    link.start((record) => setCopies((cs) => receiveCopy(cs, record).copies));
    return () => link.stop();
  }, [link]);

  const togglePin = useCallback(
    (id: string) => {
      setCopies((cs) => {
        const c = cs.find((x) => x.id === id);
        if (!c) return cs;
        if (!c.pinned) pinTimes.current[id] = Date.now();
        else delete pinTimes.current[id];
        void link?.setPinned(id, !c.pinned).catch(() => {});
        return setPinned(cs, id, !c.pinned);
      });
    },
    [link],
  );

  const ordered = orderCopies(copies, pinTimes.current);
  const pinned = ordered.filter((c) => c.pinned);
  const today = ordered.filter((c) => !c.pinned);
  const row = rowOf(copies, pinTimes.current);

  const paste = (text: string) => setMessage((m) => (m && !/\s$/.test(m) ? `${m} ${text}` : m + text));

  return (
    <KeyboardAvoidingView style={s.screen} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <View style={s.header}>
        <Text style={s.title}>Clipboard</Text>
        <LaptopBanner
          link={link}
          connecting={connecting}
          settings={settings}
          onToggle={() => setConnecting((v) => !v)}
          onConnect={(next) => {
            setSettings(next);
            setConnecting(false);
          }}
        />
      </View>

      <ScrollView style={s.list} contentContainerStyle={s.listContent} testID="copy-list">
        {pinned.length > 0 ? (
          <View testID="pinned-section">
            <Text style={s.section}>Pinned</Text>
            <View style={s.group}>
              {pinned.map((c, i) => (
                <CopyRow key={c.id} copy={c} now={now} first={i === 0} onPress={() => togglePin(c.id)} />
              ))}
            </View>
          </View>
        ) : null}
        <View style={s.sectionRow}>
          <Text style={s.section}>Today</Text>
          <Text style={s.hint}>Tap a copy to pin it</Text>
        </View>
        <View style={s.group} testID="today-section">
          {today.map((c, i) => (
            <CopyRow key={c.id} copy={c} now={now} first={i === 0} onPress={() => togglePin(c.id)} />
          ))}
        </View>
      </ScrollView>

      <View style={s.bottom}>
        <View style={s.composer}>
          <TextInput
            testID="message-field"
            style={s.field}
            value={message}
            onChangeText={setMessage}
            placeholder="Message"
            placeholderTextColor={colors.faint}
          />
          <Pressable testID="send" accessibilityRole="button" onPress={() => setMessage("")} style={[s.send, !message && s.sendOff]}>
            <Text style={s.sendText}>Send</Text>
          </Pressable>
        </View>
        <View style={s.rowBar} testID="keyboard-row">
          {row.map((c) => (
            <Chip key={c.id} testID={`chip-${c.id}`} label={chipLabel(c.text)} pinned={c.pinned} onPress={() => paste(c.text)} />
          ))}
        </View>
        {isWeb ? <Text style={s.standIn}>Stand-in: on iPhone this row sits above your keyboard</Text> : null}
        {isWeb ? <KeyboardStandIn /> : null}
      </View>
    </KeyboardAvoidingView>
  );
}

function CopyRow({ copy, now, first, onPress }: { copy: Copy; now: Date; first: boolean; onPress: () => void }) {
  return (
    <Pressable
      testID={`row-${copy.id}`}
      accessibilityRole="button"
      accessibilityLabel={`${copy.text}. ${copy.pinned ? "Pinned" : "Not pinned"}. Tap to ${copy.pinned ? "unpin" : "pin"}.`}
      onPress={onPress}
      style={({ pressed }) => [s.item, !first && s.itemLine, pressed && s.itemPressed]}
    >
      <Text numberOfLines={2} style={s.itemText}>
        {copy.text}
      </Text>
      <View style={s.meta}>
        <DeviceMark device={copy.device} color={copy.pinned ? colors.pin : colors.faint} />
        <Text style={s.metaText}>
          {copy.device === "phone" ? "Phone" : "Laptop"}, {formatWhen(copy.copied_at, now)}
        </Text>
        {copy.pinned ? (
          <View style={s.pinEnd}>
            <PinMark size={9} />
          </View>
        ) : null}
      </View>
    </Pressable>
  );
}

function LaptopBanner(props: {
  link: LaptopLink | null;
  connecting: boolean;
  settings: { address: string; code: string };
  onToggle: () => void;
  onConnect: (s: { address: string; code: string }) => void;
}) {
  const { link, connecting, settings, onToggle, onConnect } = props;
  const [address, setAddress] = useState(settings.address);
  const [code, setCode] = useState(settings.code);
  const standIn = link?.kind === "stand-in";
  const status = standIn
    ? "Laptop link (stand-in): a pretend laptop on this page"
    : link
      ? "Laptop link: connected"
      : "Laptop link: not connected";
  return (
    <View>
      <View style={s.banner} testID="laptop-banner">
        <DeviceMark device="laptop" color={colors.blue} />
        <Text style={s.bannerText} numberOfLines={2}>
          {status}
        </Text>
        {standIn ? (
          <Pressable testID="copy-on-laptop" accessibilityRole="button" onPress={() => link?.copyOnLaptop?.()} style={s.bannerButton}>
            <Text style={s.bannerButtonText}>Copy on laptop</Text>
          </Pressable>
        ) : !isWeb ? (
          <Pressable accessibilityRole="button" onPress={onToggle} style={s.bannerButton}>
            <Text style={s.bannerButtonText}>{link ? "Change" : "Connect"}</Text>
          </Pressable>
        ) : null}
      </View>
      {connecting ? (
        <View style={s.connect}>
          <TextInput style={s.connectField} value={address} onChangeText={setAddress} placeholder="Laptop address, like 192.168.1.20:8791" autoCapitalize="none" autoCorrect={false} />
          <TextInput style={s.connectField} value={code} onChangeText={setCode} placeholder="Pairing code shown on the laptop" autoCapitalize="none" autoCorrect={false} />
          <Pressable accessibilityRole="button" onPress={() => onConnect({ address, code })} style={s.connectButton}>
            <Text style={s.sendText}>Connect</Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  header: { paddingTop: Platform.OS === "ios" ? 58 : 22, paddingHorizontal: 20, paddingBottom: 6 },
  title: { fontSize: 32, fontWeight: "700", color: colors.ink, letterSpacing: 0.3, marginBottom: 10 },
  banner: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 44, paddingVertical: 5, paddingLeft: 11, paddingRight: 6, borderRadius: 10, backgroundColor: "#E6EEFC" },
  bannerText: { flex: 1, fontSize: 12, lineHeight: 15, color: "#2A4F94", fontWeight: "500" },
  bannerButton: { height: 26, paddingHorizontal: 10, borderRadius: 7, backgroundColor: colors.blue, justifyContent: "center" },
  bannerButtonText: { color: "#fff", fontSize: 12.5, fontWeight: "600" },
  connect: { marginTop: 8, gap: 6 },
  connectField: { height: 38, borderRadius: 9, backgroundColor: colors.card, paddingHorizontal: 10, fontSize: 14 },
  connectButton: { height: 38, borderRadius: 9, backgroundColor: colors.blue, alignItems: "center", justifyContent: "center" },
  list: { flex: 1 },
  listContent: { paddingHorizontal: 16, paddingBottom: 12 },
  sectionRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline" },
  section: { fontSize: 13, fontWeight: "600", color: colors.soft, marginTop: 12, marginBottom: 6, marginLeft: 4 },
  hint: { fontSize: 12, color: colors.faint, marginRight: 4 },
  group: { backgroundColor: colors.card, borderRadius: 13, overflow: "hidden" },
  item: { paddingHorizontal: 14, paddingVertical: 10 },
  itemLine: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  itemPressed: { backgroundColor: "#F0F1F4" },
  itemText: { fontSize: 15, lineHeight: 20, color: colors.ink },
  meta: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 4 },
  metaText: { fontSize: 12.5, color: colors.soft },
  pinEnd: { marginLeft: "auto" },
  bottom: { backgroundColor: colors.bg, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  composer: { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 12, paddingTop: 8, paddingBottom: 8 },
  field: { flex: 1, height: 38, borderRadius: 19, backgroundColor: colors.card, borderWidth: StyleSheet.hairlineWidth, borderColor: "#C9CBD1", paddingHorizontal: 14, fontSize: 15, color: colors.ink },
  send: { height: 38, paddingHorizontal: 14, borderRadius: 19, backgroundColor: colors.blue, justifyContent: "center" },
  sendOff: { opacity: 0.4 },
  sendText: { color: "#fff", fontSize: 15, fontWeight: "600" },
  rowBar: { flexDirection: "row", gap: 6, paddingHorizontal: 8, paddingVertical: 7, backgroundColor: colors.board },
  standIn: { fontSize: 11.5, color: colors.soft, textAlign: "center", paddingVertical: 5, backgroundColor: colors.board },
});
