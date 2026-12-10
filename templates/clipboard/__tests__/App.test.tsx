import React from "react";
import { fireEvent, render, screen } from "@testing-library/react-native";

import App from "../App";
import { StandInLaptopLink } from "../src/laptopLink";

test("tapping a chip pastes its text into the message field; the pinned copy stays first", async () => {
  await render(<App link={null} />);
  const chips = screen.getByTestId("keyboard-row").children as any[];
  expect(chips).toHaveLength(3);
  // pinned address first in the row, then the latest two
  expect(screen.getByTestId("chip-s5")).toBeTruthy();
  expect(screen.getByTestId("chip-s1")).toBeTruthy();
  expect(screen.getByTestId("chip-s2")).toBeTruthy();

  await fireEvent.press(screen.getByTestId("chip-s1"));
  expect(screen.getByTestId("message-field").props.value).toBe("https://relate.devpost.com/rules");
  await fireEvent.press(screen.getByTestId("chip-s5"));
  expect(screen.getByTestId("message-field").props.value).toBe(
    "https://relate.devpost.com/rules 742 Alder Lane, Palo Alto, CA 94301",
  );

  // the address is in the Pinned section at the top
  expect(screen.getByTestId("pinned-section")).toBeTruthy();
  expect(screen.getByTestId("row-s5")).toBeTruthy();
});

test("pinning a copy moves it to the top section and the row; unpinning sends it back", async () => {
  await render(<App link={null} />);
  await fireEvent.press(screen.getByTestId("row-s3")); // Gate 14
  expect(screen.getByTestId("chip-s3")).toBeTruthy();
  await fireEvent.press(screen.getByTestId("row-s3"));
  expect(screen.queryByTestId("chip-s3")).toBeNull();
});

test("a stand-in link shows its honest label", async () => {
  await render(<App link={new StandInLaptopLink()} />);
  expect(screen.getByText("Laptop link (stand-in): a pretend laptop on this page")).toBeTruthy();
});
