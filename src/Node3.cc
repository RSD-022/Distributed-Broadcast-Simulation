/*
 * Node3.cc
 * Original author: oudai
 */

#include <vector>
#include <limits>
#include <omnetpp.h>
#include "DiffuseMessage_m.h"

using namespace omnetpp;

class Node3 : public cSimpleModule
{
private:
    bool done = false;
    bool initiator = false;

    std::vector<int> N;

    // Fix 4: actual output gate corresponding to each neighbor.
    std::vector<int> outGate;

    // Fix 5: measurements.
    long sent = 0;
    long received = 0;
    long duplicates = 0;
    long zEntriesSent = 0;

    bool informed = false;
    simtime_t firstReception;

    // Fix 7: crash and message loss.
    bool crashed = false;
    double crashProb = 0;
    double lossProb = 0;
    long lost = 0;

    // Step 7b: timing, response and Byzantine failures.
    double lateProb = 0;      // chance that one copy is sent late
    simtime_t lateDelay = 0;  // extra delay added to a late copy
    long late = 0;

    double wrongProb = 0;     // chance that the node forgets one neighbour
    long wrong = 0;           // 1 if this node made the mistake

    double byzProb = 0;       // chance that the node is Byzantine
    bool byzantine = false;

protected:
    virtual void initialize() override;
    virtual void handleMessage(cMessage *msg) override;
    virtual void finish() override;
    void sendWithLoss(DiffuseMessage *packet, int gateIndex);
    int networkSize();
};

Define_Module(Node3);


// Number of nodes in the network (needed by a Byzantine node).
int Node3::networkSize()
{
    cModule *parent = getParentModule();
    if (parent != nullptr && parent->getSubmodule("node", 0) != nullptr)
        return parent->getSubmoduleVectorSize("node");
    return getIndex() + 1;
}


void Node3::initialize()
{
    // Fix 3: gateSize() works even when there are zero gates.
    int gateSizeOut = gateSize("gate$o");

    // Fixes 3 and 4: inspect only existing gates and retain their indices.
    for (int g = 0; g < gateSizeOut; g++) {
        cGate *nextGate = gate("gate$o", g)->getNextGate();

        if (nextGate != nullptr) {
            int neighborIndex =
                nextGate->getOwnerModule()->getIndex();

            N.push_back(neighborIndex);
            outGate.push_back(g);

            EV << "Neighbor " << neighborIndex
               << " uses output gate " << g << endl;
        }
    }

    // Fix 1: configurable initiator.
    initiator = par("initiator").boolValue();
    crashProb = par("crashProb").doubleValue();
    lossProb = par("lossProb").doubleValue();
    lateProb = par("lateProb").doubleValue();
    lateDelay = par("lateDelay").doubleValue();
    wrongProb = par("wrongProb").doubleValue();
    byzProb = par("byzProb").doubleValue();

    if (!(crashProb >= 0 && crashProb <= 1) ||
        !(lossProb >= 0 && lossProb <= 1) ||
        !(lateProb >= 0 && lateProb <= 1) ||
        !(wrongProb >= 0 && wrongProb <= 1) ||
        !(byzProb >= 0 && byzProb <= 1)) {
        throw cRuntimeError(
           "all failure probabilities must be between 0 and 1"
        );
     }

      crashed = !initiator &&
          crashProb > 0 &&
          uniform(0, 1) < crashProb;

    if (crashed) {
        getDisplayString().setTagArg("i", 1, "gray");
        return;
    }

    // Step 7b: a probability of 0 draws no random number, so older
    // campaigns keep exactly the same results.
    byzantine = !initiator &&
        byzProb > 0 &&
        uniform(0, 1) < byzProb;

    if (initiator) {
        // Fix 5: source is informed at simulation start.
        informed = true;
        firstReception = simTime();

        DiffuseMessage *msg =
            new DiffuseMessage("diffusion v3");

        msg->setInformation(2026);

        // Fix 2: explicitly append source and neighbor IDs.
        msg->appendZ(getIndex());

        for (int i = 0; i < N.size(); i++) {
            msg->appendZ(N[i]);
        }

        // Fix 4: send only through connected output gates.
        for (int k = 0; k < outGate.size(); k++) {
            // Fix 7: count each transmitted copy.
            sendWithLoss(msg->dup(), outGate[k]);
        }

        getDisplayString().setTagArg("i", 1, "red");
        done = true;

        delete msg;
    }
}


void Node3::handleMessage(cMessage *msg)
{
    // Fix 5: count every arrival, including duplicates.
    received++;
    if (crashed) {
       delete msg;
       return;
    }

    if (done) {
        duplicates++;
    }

    if (!done) {
        // Fix 5: record only the first reception time.
        informed = true;
        firstReception = simTime();

        DiffuseMessage *receivedMsg =
            check_and_cast<DiffuseMessage *>(msg);

        int t = receivedMsg->getZArraySize();
        std::vector<int> missingZ;

        // Original logic: find neighbors absent from received Z.
        for (int i = 0; i < N.size(); i++) {
            bool existe = false;
            int j = 0;

            while (j < t && !existe) {
                if (receivedMsg->getZ(j) == N[i]) {
                    existe = true;
                }

                j++;
            }

            if (!existe) {
                missingZ.push_back(i);
            }
        }

        // Step 7b, response failure: the node computes a wrong result.
        // It forgets one neighbour that should have received the message,
        // and it does not add that neighbour to Z either.
        if (!missingZ.empty() &&
            wrongProb > 0 &&
            uniform(0, 1) < wrongProb) {
            int r = intuniform(0, (int)missingZ.size() - 1);
            missingZ.erase(missingZ.begin() + r);
            wrong++;
        }

        // Original logic: extend Z before sending copies.
        for (int k = 0; k < missingZ.size(); k++) {
            receivedMsg->appendZ(N[missingZ[k]]);
        }

        // Step 7b, Byzantine failure: the node sends contradictory
        // information. It claims that every node of the network is
        // already covered, so the receivers believe nobody needs a copy.
        if (byzantine) {
            int n = networkSize();
            for (int id = 0; id < n; id++) {
                bool present = false;
                for (int j = 0; j < receivedMsg->getZArraySize(); j++) {
                    if (receivedMsg->getZ(j) == id) {
                        present = true;
                        break;
                    }
                }
                if (!present) {
                    receivedMsg->appendZ(id);
                }
            }
        }

        for (int k = 0; k < missingZ.size(); k++) {
            // Fix 5: count each transmitted copy.
            sendWithLoss(
                        receivedMsg->dup(),
                        outGate[missingZ[k]]
            );
        }
    }

    getDisplayString().setTagArg("i", 1, "red");
    done = true;

    delete msg;
}


void Node3::sendWithLoss(
    DiffuseMessage *packet,
    int gateIndex
)
{
    // Count every attempted transmission.
    sent++;
    zEntriesSent += packet->getZArraySize();

    // Omission failure: the copy is never sent.
    if (lossProb > 0 && uniform(0, 1) < lossProb) {
        lost++;
        delete packet;
        return;
    }

    // Timing failure: the copy is sent, but after an extra delay.
    if (lateProb > 0 && uniform(0, 1) < lateProb) {
        late++;
        sendDelayed(packet, lateDelay, "gate$o", gateIndex);
        return;
    }

    send(packet, "gate$o", gateIndex);
}

void Node3::finish()
{
    // Fix 5: write node-level results to the scalar output.
    recordScalar("sent", sent);
    recordScalar("received", received);
    recordScalar("duplicates", duplicates);
    recordScalar("zEntriesSent", zEntriesSent);
    recordScalar("informed", informed ? 1 : 0);

    // An uninformed node must not appear to receive at time zero.
    double arrivalTime = informed
        ? firstReception.dbl()
        : std::numeric_limits<double>::quiet_NaN();

    recordScalar("firstReceptionTime", arrivalTime, "s");
    recordScalar("crashed", crashed ? 1 : 0);
    recordScalar("lost", lost);

    // Step 7b.
    recordScalar("late", late);
    recordScalar("wrong", wrong);
    recordScalar("byzantine", byzantine ? 1 : 0);
}
