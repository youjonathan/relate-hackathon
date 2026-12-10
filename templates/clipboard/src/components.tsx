import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { Device } from "./copies";

export const colors = {
  bg: "#F2F2F7",
  card: "#FFFFFF",
  ink: "#111114",
  soft: "#6C6C72",
  faint: "#A1A1A8",
  line: "#E3E3E8",
  blue: "#0A6CF5",
  pin: "#F08A00",
  pinSoft: "#FFF4E0",
  key: "#FFFFFF",
  keyDark: "#ADB3BC",
  board: "#D1D4DA",
};

// A phone or a laptop, drawn with plain views.
export function DeviceMark({ device, color = colors.soft }: { device: Device; color?: string }) {
  if (device === "phone") {
    return (
      <View testID="mark-phone" style={[marks.phone, { borderColor: color }]}>
        <View style={[marks.phoneBar, { backgroundColor: color }]} />
      </View>
    );
  }
  return (
    <View testID="mark-laptop" style={marks.laptopWrap}>
      <View style={[marks.laptopScreen, { borderColor: color }]} />
      <View style={[marks.laptopBase, { backgroundColor: color }]} />
    </View>
  );
}

// A pin: a round head with a short needle.
export function PinMark({ size = 9 }: { size?: number }) {
  return (
    <View testID="mark-pin" style={{ alignItems: "center", width: size }}>
      <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.pin }} />
      <View style={{ width: 1.5, height: size * 0.55, backgroundColor: colors.pin }} />
    </View>
  );
}

export function Chip({ label, pinned, onPress, testID }: { label: string; pinned: boolean; onPress: () => void; testID: string }) {
  return (
    <Pressable testID={testID} accessibilityRole="button" onPress={onPress} style={({ pressed }) => [chip.base, pressed && chip.pressed]}>
      {pinned ? (
        <View style={chip.pin}>
          <PinMark size={7} />
        </View>
      ) : null}
      <Text numberOfLines={3} style={[chip.text, pinned && chip.textPinned]}>
        {label}
      </Text>
    </Pressable>
  );
}

const ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm"];

// A drawn keyboard, only to show where the row sits on a phone.
export function KeyboardStandIn() {
  return (
    <View testID="keyboard-stand-in" style={kb.board} pointerEvents="none">
      {ROWS.map((row, i) => (
        <View key={row} style={[kb.row, i === 1 && { paddingHorizontal: 16 }]}>
          {i === 2 ? <View style={[kb.key, kb.wide, kb.dark]} /> : null}
          {row.split("").map((k) => (
            <View key={k} style={kb.key}>
              <Text style={kb.letter}>{k}</Text>
            </View>
          ))}
          {i === 2 ? <View style={[kb.key, kb.wide, kb.dark]} /> : null}
        </View>
      ))}
      <View style={kb.row}>
        <View style={[kb.key, kb.wide, kb.dark]} />
        <View style={[kb.key, kb.space]}>
          <Text style={kb.letter}>space</Text>
        </View>
        <View style={[kb.key, kb.return, kb.dark]} />
      </View>
    </View>
  );
}

const marks = StyleSheet.create({
  phone: { width: 10, height: 15, borderWidth: 1.5, borderRadius: 3, alignItems: "center", justifyContent: "flex-end", paddingBottom: 1.5 },
  phoneBar: { width: 4, height: 1.5, borderRadius: 1 },
  laptopWrap: { width: 18, height: 15, alignItems: "center", justifyContent: "center" },
  laptopScreen: { width: 14, height: 9, borderWidth: 1.5, borderRadius: 2 },
  laptopBase: { width: 18, height: 2, borderRadius: 1, marginTop: 1.5 },
});

const chip = StyleSheet.create({
  base: {
    flex: 1,
    minHeight: 56,
    borderRadius: 9,
    backgroundColor: colors.key,
    paddingHorizontal: 8,
    paddingVertical: 6,
    justifyContent: "center",
    shadowColor: "#000",
    shadowOpacity: 0.18,
    shadowRadius: 0,
    shadowOffset: { width: 0, height: 1 },
  },
  pressed: { backgroundColor: "#E4E7EC" },
  pin: { position: "absolute", top: 5, right: 6 },
  text: { fontSize: 12, lineHeight: 14.5, color: colors.ink, fontWeight: "500" },
  textPinned: { paddingRight: 8 },
});

const kb = StyleSheet.create({
  board: { backgroundColor: colors.board, paddingTop: 8, paddingBottom: 22, paddingHorizontal: 3, gap: 9 },
  row: { flexDirection: "row", justifyContent: "center", gap: 6 },
  key: {
    height: 40,
    flex: 1,
    maxWidth: 34,
    borderRadius: 5,
    backgroundColor: colors.key,
    alignItems: "center",
    justifyContent: "center",
    shadowColor: "#000",
    shadowOpacity: 0.3,
    shadowRadius: 0,
    shadowOffset: { width: 0, height: 1 },
  },
  dark: { backgroundColor: colors.keyDark },
  wide: { maxWidth: 46, flex: 1.4 },
  space: { maxWidth: 400, flex: 5 },
  return: { maxWidth: 80, flex: 2 },
  letter: { fontSize: 18, color: colors.ink },
});
