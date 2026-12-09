import SwiftUI

struct ContentView: View {
    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 44, weight: .medium))
                    .accessibilityHidden(true)

                Text("Hello, world!")
                    .font(.largeTitle.bold())

                Text("Cosmetic Image Search")
                    .font(.title3)
                    .foregroundStyle(.secondary)

                NavigationLink("Server settings") {
                    ServerSettingsView()
                }
                .buttonStyle(.borderedProminent)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding()
            .navigationTitle("Cosmetic Image Search")
        }
    }
}
