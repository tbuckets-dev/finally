import { render, screen } from "@testing-library/react";
import Sparkline from "../Sparkline";

describe("Sparkline", () => {
  it("renders an svg with the contract test id and no line before 2 points", () => {
    render(<Sparkline ticker="AAPL" points={[{ time: 1, value: 1 }]} />);
    const svg = screen.getByTestId("sparkline-AAPL");
    expect(svg.tagName.toLowerCase()).toBe("svg");
    expect(svg.querySelector("polyline")).toBeNull();
  });
  it("draws a green polyline when rising and red when falling", () => {
    const { rerender } = render(
      <Sparkline
        ticker="AAPL"
        points={[
          { time: 1, value: 1 },
          { time: 2, value: 2 },
        ]}
      />,
    );
    expect(screen.getByTestId("sparkline-AAPL").querySelector("polyline")?.getAttribute("stroke")).toBe("#22c55e");
    rerender(
      <Sparkline
        ticker="AAPL"
        points={[
          { time: 1, value: 2 },
          { time: 2, value: 1 },
        ]}
      />,
    );
    expect(screen.getByTestId("sparkline-AAPL").querySelector("polyline")?.getAttribute("stroke")).toBe("#ef4444");
  });
});
